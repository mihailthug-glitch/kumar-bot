"""Admin Control Center backend for KUMAR OS 3.0."""
from __future__ import annotations

import asyncio
import html
from uuid import uuid4
from kumar_os_state import VERSION, notify
import time
from typing import Any
from kumar_os_local_account import linked

from kumar_os_roles import (
    OWNER_TELEGRAM_ID,
    is_system_owner,
    resolve_os_role,
    has_permission,
    ROLE_OWNER,
    ROLE_ADMIN,
    ROLE_USER,
    get_admin_permissions,
    set_admin_permissions,
    DEFAULT_ADMIN_PERMS,
)
from kumar_os_plans import PLAN_FREE, PLAN_PRO, PLAN_ULTRA, PLAN_LABELS, MODULES
from kumar_os_core import (
    ensure_os_fields,
    get_plan,
    admin_set_plan,
    get_stats_summary,
    set_module,
)
from kumar_os_audit import audit, list_audit, audit_count
from kumar_os_modules import list_module_cards, account_summary


def system_overview(app) -> dict[str, Any]:
    g = app.get_global_data()
    economy = g.get("economy") or {}
    now = time.time()
    day_ago = now - 86400

    total = free = pro = ultra = admins = owners = 0
    active = 0
    modules_on = 0
    autos = 0
    accounts = 0

    aa = g.get("account_ai_accounts") or {}
    if isinstance(aa, dict):
        accounts = sum(1 for r in aa.values() if linked(r))

    for uid, e in economy.items():
        if not isinstance(e, dict) or not str(uid).isdigit():
            continue
        uid_i = int(uid)
        ensure_os_fields(e, uid_i)
        total += 1
        plan = get_plan(e, uid_i)
        if plan == PLAN_ULTRA:
            ultra += 1
        elif plan == PLAN_PRO:
            pro += 1
        else:
            free += 1
        role = resolve_os_role(uid_i, e, app)
        if role == ROLE_OWNER:
            owners += 1
        elif role == ROLE_ADMIN:
            admins += 1
        last = max(float(e.get("last_active_ts") or 0), float(e.get("os_stats",{}).get("last_open_ts") or 0))
        if last >= day_ago:
            active += 1
        modules_on += sum(1 for v in (e.get("os_modules") or {}).values() if v)
        autos += sum(bool(a.get("enabled")) for a in e.get("os_automations",[]) if isinstance(a,dict))

    return {
        "users_total": total,
        "users_active_24h": active,
        "plan_free": free,
        "plan_pro": pro,
        "plan_ultra": ultra,
        "admins": admins,
        "owners": owners,
        "accounts_connected": accounts,
        "modules_on_total": modules_on,
        "automations_total": autos,
        "audit_events": audit_count(app),
        "audit_recent": list_audit(app, limit=5),
    }


def list_users(
    app,
    *,
    page: int = 0,
    page_size: int = 10,
    query: str = "",
    plan_filter: str = "",
    role_filter: str = "",
    sort: str = "activity",
    selection: str = "all",
) -> dict[str, Any]:
    g = app.get_global_data()
    economy = g.get("economy") or {}
    q = (query or "").strip().lower()
    cache = getattr(app,"_os_directory_cache",None)
    if cache is None:
        cache = {}
        app._os_directory_cache = cache
    key = (q,plan_filter,role_filter,sort,selection)
    previous = cache.get(key)
    def page_of(rows):
        size = max(1,min(15,int(page_size)))
        pages = max(1,(len(rows)+size-1)//size)
        index = min(max(0,int(page)),pages-1)
        return {"users":rows[index*size:(index+1)*size],"page":index,"page_size":size,
                "total":len(rows),"pages":pages}
    if previous and time.monotonic()-previous[0] < 12:
        return page_of(previous[1])
    rows = []

    for uid, e in economy.items():
        if not isinstance(e, dict) or not str(uid).isdigit():
            continue
        uid_i = int(uid)
        plan = PLAN_ULTRA if is_system_owner(uid_i) else str(e.get("os_plan") or PLAN_FREE).lower()
        role = resolve_os_role(uid_i, e, app)
        name = str(e.get("nickname") or e.get("name") or "")
        if q:
            if q not in str(uid_i) and q not in name.lower() and q.lstrip("@") not in str(e.get("os_username") or "").lower():
                continue
        if plan_filter and plan != plan_filter:
            continue
        if role_filter and role != role_filter:
            continue
        connected = linked((g.get("account_ai_accounts") or {}).get(str(uid_i)))
        if selection in ("admin","user","owner") and role != selection:
            continue
        if selection == "connected" and not connected:
            continue
        if selection == "active" and max(e.get("last_active_ts") or 0, (e.get("os_stats") or {}).get("last_open_ts") or 0) < time.time()-86400:
            continue
        rows.append({
            "id": uid_i,
            "name": name or f"id{uid_i}",
            "role": role,
            "plan": plan,
            "balance": int(e.get("balance") or 0),
            "modules_on": sum(1 for v in (e.get("os_modules") or {}).values() if v),
            "automations": len(e.get("os_automations") or []),
            "last_active_ts": float(e.get("last_active_ts") or 0),
            "account": linked((g.get("account_ai_accounts") or {}).get(str(uid_i))),
        })

    if sort == "plan":
        rows.sort(key=lambda r: ({"free":0,"pro":1,"ultra":2}.get(r["plan"],0),r["id"]),reverse=True)
    elif sort == "balance":
        rows.sort(key=lambda r: r["balance"], reverse=True)
    elif sort == "modules":
        rows.sort(key=lambda r: r["modules_on"], reverse=True)
    else:
        rows.sort(key=lambda r: r["last_active_ts"], reverse=True)

    if len(cache)>=6:
        cache.clear()
    cache[key]=(time.monotonic(),rows)
    return page_of(rows)


def user_card(app, target_id: int) -> dict[str, Any]:
    e = app.get_user_economy(target_id)
    ensure_os_fields(e, target_id)
    plan = get_plan(e, target_id)
    role = resolve_os_role(target_id, e, app)
    cards = list_module_cards(e)
    # force owner view of modules as available
    if is_system_owner(target_id):
        for c in cards:
            c["allowed"] = True
            if c["status"] in ("ready", "partial"):
                c["toggleable"] = True
    stats = get_stats_summary(e)
    acc = account_summary(app, target_id)
    autos = e.get("os_automations") or []
    return {
        "id": target_id,
        "name": str(e.get("nickname") or e.get("name") or ""),
        "role": role,
        "plan": plan,
        "plan_label": PLAN_LABELS.get(plan, plan),
        "plan_ts": float(e.get("os_plan_ts") or 0),
        "balance": int(e.get("balance") or 0),
        "modules": cards,
        "stats": stats,
        "account": acc,
        "automations": {
            "total": len(autos),
            "active": sum(1 for a in autos if a.get("enabled")),
            "disabled": sum(1 for a in autos if not a.get("enabled")),
        },
        "last_active_ts": float(e.get("last_active_ts") or 0),
        "admin_notes": str(e.get("os_admin_notes") or ""),
        "username": e.get("os_username"),
        "admin_perms": get_admin_permissions(e) if role == ROLE_ADMIN else {},
        "is_owner": is_system_owner(target_id),
    }


async def admin_change_plan(app, actor_id: int, target_id: int, plan: str, reason: str = "") -> str:
    actor_e = app.get_user_economy(actor_id)
    if not has_permission(actor_id, actor_e, "plans_manage", app) and not is_system_owner(actor_id):
        raise PermissionError("Нет права plans_manage")
    target = app.get_user_economy(target_id)
    old, new = await admin_set_plan(target, plan, admin_id=actor_id, target_id=target_id)
    if old == new:
        return "Тариф уже установлен."
    audit(
        app,
        actor_id=actor_id,
        actor_role=resolve_os_role(actor_id, actor_e, app),
        action="plan_set",
        target_id=target_id,
        old=old,
        new=new,
        reason=reason,
    )
    try:
        app.log_admin_action(f"{actor_id}: OS plan {old}->{new} for {target_id}")
    except Exception:
        pass
    return f"{old} → {new}"


async def admin_set_role(app, actor_id: int, target_id: int, role: str) -> str:
    if not is_system_owner(actor_id):
        raise PermissionError("Только OWNER назначает ADMIN")
    if is_system_owner(target_id):
        raise PermissionError("Нельзя изменить роль OWNER")
    role = str(role or ROLE_USER).lower()
    if role not in (ROLE_USER, ROLE_ADMIN):
        raise ValueError("Роль: user или admin")
    target = app.get_user_economy(target_id)
    old = resolve_os_role(target_id, target, app=None)
    if old == role and target.get("os_role") == role:
        return "Роль уже установлена."
    notify(target,"security","Роль KUMAR OS изменена на "+role.upper()+".")
    target["os_role"] = role
    if role == ROLE_ADMIN:
        set_admin_permissions(target, DEFAULT_ADMIN_PERMS)
    else:
        target["os_admin_perms"] = {}
    audit(
        app,
        actor_id=actor_id,
        actor_role=ROLE_OWNER,
        action="role_set",
        target_id=target_id,
        old=old,
        new=role,
    )
    return f"{old} → {role}"


def admin_toggle_module(app, actor_id: int, target_id: int, module_id: str, enable: bool) -> str:
    actor_e = app.get_user_economy(actor_id)
    if not has_permission(actor_id, actor_e, "modules_manage", app) and not is_system_owner(actor_id):
        raise PermissionError("Нет права modules_manage")
    target = app.get_user_economy(target_id)
    if is_system_owner(target_id):
        raise PermissionError("Настройки OWNER защищены.")
    previous = bool(target.get("os_modules",{}).get(module_id))
    if previous == enable:
        return "Модуль уже настроен."
    ok, msg = set_module(target, module_id, enable, user_id=target_id)
    if not ok:
        raise ValueError(msg)
    audit(
        app,
        actor_id=actor_id,
        actor_role=resolve_os_role(actor_id, actor_e, app),
        action="module_toggle",
        target_id=target_id,
        old=previous,
        new=enable,
        reason=module_id,
    )
    return "OK"


def list_admins(app) -> list[dict]:
    g = app.get_global_data()
    out = []
    for uid, e in (g.get("economy") or {}).items():
        if not isinstance(e, dict) or not str(uid).isdigit():
            continue
        uid_i = int(uid)
        role = resolve_os_role(uid_i, e, app)
        if role in (ROLE_ADMIN, ROLE_OWNER):
            out.append({
                "id": uid_i,
                "name": str(e.get("nickname") or e.get("name") or ""),
                "role": role,
                "perms": get_admin_permissions(e) if role == ROLE_ADMIN else "ALL",
            })
    out.sort(key=lambda r: (0 if r["role"] == ROLE_OWNER else 1, r["id"]))
    return out


# ---------------------------------------------------------------------------
# Analytics / Health / Notifications / Feature flags
# ---------------------------------------------------------------------------

def analytics_snapshot(app) -> dict[str, Any]:
    """Build analytics from existing economy + audit (no invented history)."""
    g = app.get_global_data()
    economy = g.get("economy") or {}
    now = time.time()
    day, week, month = now - 86400, now - 7 * 86400, now - 30 * 86400

    new_d = new_w = new_m = 0
    active_d = active_w = 0
    pro_buys = 0
    ultra_grants = 0

    for uid, e in economy.items():
        if not isinstance(e, dict) or not str(uid).isdigit():
            continue
        uid_i = int(uid)
        ensure_os_fields(e, uid_i)
        # approximate "registration" via first activity / plan_ts / free ts
        born = float(e.get("created_ts") or 0)
        last = max(float(e.get("last_active_ts") or 0), float(e.get("os_stats",{}).get("last_open_ts") or 0))
        if born >= day:
            new_d += 1
        if born >= week:
            new_w += 1
        if born >= month:
            new_m += 1
        if last >= day:
            active_d += 1
        if last >= week:
            active_w += 1
        for ev in (e.get("os_purchase_log") or []):
            if not isinstance(ev, dict):
                continue
            ts = float(ev.get("ts") or 0)
            if ev.get("event") == "purchase_pro" and ts >= month:
                pro_buys += 1
            if ev.get("event") == "plan_set" and ev.get("to") == PLAN_ULTRA and ts >= month:
                ultra_grants += 1

    # module usage aggregate
    mod_on = {mid: 0 for mid in MODULES}
    for uid, e in economy.items():
        if not isinstance(e, dict):
            continue
        for mid, on in (e.get("os_modules") or {}).items():
            if on and mid in mod_on:
                mod_on[mid] += 1

    return {
        "new_users_1d": new_d,
        "new_users_7d": new_w,
        "new_users_30d": new_m,
        "active_1d": active_d,
        "active_7d": active_w,
        "pro_purchases_30d": pro_buys,
        "ultra_grants_30d": ultra_grants,
        "modules_enabled_counts": mod_on,
    }


def system_health(app) -> dict[str, Any]:
    g = app.get_global_data()
    models = list(getattr(app, "ACTIVE_MODELS", []) or [])
    img = list(getattr(app, "ACTIVE_IMAGE_MODELS", []) or [])
    status = dict(getattr(app, "MODEL_STATUS", {}) or {})
    last = getattr(app, "LAST_WORKING_MODEL", None)
    aa = g.get("account_ai_accounts") or {}
    sessions = 0
    if isinstance(aa, dict):
        sessions = sum(1 for r in aa.values() if linked(r))

    # memory footprint hint
    try:
        import sys
        mem_users = sum(1 for k, e in (g.get("economy") or {}).items() if isinstance(e, dict) and str(k).isdigit())
    except Exception:
        mem_users = 0

    flags = g.get("os_feature_flags")
    if not isinstance(flags, dict):
        flags = {}
        g["os_feature_flags"] = flags

    return {
        "os_version": VERSION,
        "users_in_memory": mem_users,
        "ai_text_models": models[:6],
        "ai_image_models": img[:4],
        "ai_last_working": last,
        "ai_status_keys": list(status.keys())[:12],
        "telethon_sessions": sessions,
        "feature_flags": dict(flags),
        "audit_size": audit_count(app),
    }


def get_feature_flags(app) -> dict[str, bool]:
    g = app.get_global_data()
    flags = g.setdefault("os_feature_flags", {})
    if not isinstance(flags, dict):
        flags = {}
        g["os_feature_flags"] = flags
    defaults = {
        "os_enabled": True,
        "pro_purchase_enabled": True,
        "automations_enabled": True,
        "modules_enabled": True,
        "maintenance": False,
    }
    for k, v in defaults.items():
        flags.setdefault(k, v)
    return flags


def set_feature_flag(app, actor_id: int, key: str, value: bool) -> None:
    if not is_system_owner(actor_id):
        raise PermissionError("Только OWNER")
    flags = get_feature_flags(app)
    if key not in flags:
        raise ValueError("Неизвестный flag")
    old = flags.get(key)
    if old == bool(value):
        return
    flags[key] = bool(value)
    audit(
        app,
        actor_id=actor_id,
        actor_role=ROLE_OWNER,
        action="feature_flag",
        old={key: old},
        new={key: bool(value)},
    )


def queue_broadcast(app, actor_id: int, text: str, segment: str = "all") -> dict:
    """Queue a broadcast job in global data; actual send is paced by caller."""
    if not has_permission(actor_id, app.get_user_economy(actor_id), "notifications_send", app) and not is_system_owner(actor_id):
        raise PermissionError("Нет права notifications_send")
    text = str(text or "").strip()
    if not text or len(text) > 1000:
        raise ValueError("Текст 1…1000 символов")
    segment = str(segment or "all").lower()
    if segment not in ("all", "free", "pro", "ultra", "admin"):
        raise ValueError("Сегмент: all|free|pro|ultra|admin")

    g = app.get_global_data()
    jobs = g.setdefault("os_broadcasts", [])
    if not isinstance(jobs, list):
        jobs = []
        g["os_broadcasts"] = jobs
    job = {
        "id": uuid4().hex[:16],
        "actor_id": int(actor_id),
        "text": text,
        "segment": segment,
        "created_ts": time.time(),
        "status": "queued",
        "sent": 0,
        "failed": 0,
        "blocked": 0,
    }
    jobs.append(job)
    if len(jobs) > 50:
        del jobs[:-50]
    audit(
        app,
        actor_id=actor_id,
        actor_role=resolve_os_role(actor_id, app.get_user_economy(actor_id), app),
        action="broadcast_queue",
        new={"segment": segment, "len": len(text)},
    )
    return job


def target_ids_for_segment(app, segment: str) -> list[int]:
    g = app.get_global_data()
    ids = []
    for uid, e in (g.get("economy") or {}).items():
        if not isinstance(e, dict) or not str(uid).isdigit():
            continue
        uid_i = int(uid)
        ensure_os_fields(e, uid_i)
        plan = get_plan(e, uid_i)
        role = resolve_os_role(uid_i, e, app)
        if segment == "all":
            ids.append(uid_i)
        elif segment == plan:
            ids.append(uid_i)
        elif segment == "admin" and role in (ROLE_ADMIN, ROLE_OWNER):
            ids.append(uid_i)
    return ids


async def run_broadcast(app, job_id: str, send_fn) -> dict:
    """send_fn(user_id, text) -> bool. Respects basic pacing via await between calls by caller."""
    g = app.get_global_data()
    jobs = g.get("os_broadcasts") or []
    job = next((j for j in jobs if j.get("id") == job_id), None)
    if not job:
        raise ValueError("Job not found")
    if job.get("status") != "queued":
        return job
    actor = job["actor_id"]
    if not has_permission(actor, app.get_user_economy(actor), "notifications_send", app):
        raise PermissionError("Право рассылки отозвано.")
    job["status"] = "running"
    await app.save_memory_to_storage(reason="os_broadcast_start")
    ids = job.get("recipients")
    if ids is None:
        ids = target_ids_for_segment(app, job["segment"])
    text = "<b>KUMAR OS</b>\n" + html.escape(job["text"])
    for uid in dict.fromkeys(ids):
        if not has_permission(actor, app.get_user_economy(actor), "notifications_send", app):
            job["status"] = "stopped"
            break
        try:
            ok = await send_fn(uid, text)
            if ok:
                job["sent"] += 1
                notify(app.get_user_economy(uid), "admin", job["text"])
            else:
                job["failed"] += 1
        except Exception as exc:
            if type(exc).__name__ == "TelegramForbiddenError":
                job["blocked"] += 1
            else:
                job["failed"] += 1
        await asyncio.sleep(0.07)
    else:
        job["status"] = "done"
    job["finished_ts"] = time.time()
    return job



def set_admin_note(app, actor_id: int, target_id: int, note: str) -> None:
    actor_e = app.get_user_economy(actor_id)
    if not has_permission(actor_id, actor_e, "users_manage", app) and not is_system_owner(actor_id):
        raise PermissionError("Нет права users_manage")
    target = app.get_user_economy(target_id)
    ensure_os_fields(target, target_id)
    old = str(target.get("os_admin_notes") or "")
    target["os_admin_notes"] = str(note or "")[:500]
    audit(
        app,
        actor_id=actor_id,
        actor_role=resolve_os_role(actor_id, actor_e, app),
        action="admin_note",
        target_id=target_id,
        old=old[:80],
        new=str(note or "")[:80],
    )


def admin_update_permissions(app, actor_id: int, target_id: int, changes: dict[str, bool]) -> dict[str, bool]:
    """OWNER-only permission editor for an existing KUMAR OS administrator."""
    if not is_system_owner(actor_id):
        raise PermissionError("Только OWNER может менять права администраторов")
    if is_system_owner(target_id):
        raise PermissionError("Права OWNER неизменяемы")
    target = app.get_user_economy(target_id)
    if resolve_os_role(target_id, target, app) != ROLE_ADMIN:
        raise ValueError("Пользователь не является администратором")
    current = get_admin_permissions(target)
    for key, value in (changes or {}).items():
        if key in ("admin_manage","system_manage","admins_manage"):
            raise ValueError("Право закреплено за OWNER.")
        if key not in current:
            raise ValueError("Неизвестное право")
        current[key] = bool(value)
    notify(target,"security","Владелец изменил административные права профиля.")
    set_admin_permissions(target, current)
    audit(app, actor_id=actor_id, actor_role=ROLE_OWNER, action="admin_permissions_set",
          target_id=target_id, old="updated", new=",".join(k for k,v in current.items() if v))
    return current


def change_cap(app, actor, target, key, value):
    from kumar_os_plans import get_limits
    if not has_permission(actor, app.get_user_economy(actor), "users_manage", app) or is_system_owner(target):
        raise PermissionError("Изменение лимита не разрешено.")
    econ = app.get_user_economy(target)
    ensure_os_fields(econ,target)
    cap = get_limits(econ["os_plan"]).get(key)
    if key not in ("max_modules_on","max_automations") or type(value) is not int or not 0 <= value <= cap:
        raise ValueError("Лимит должен быть в пределах тарифа.")
    used = (sum(bool(v) for v in econ["os_modules"].values()) if key=="max_modules_on" else len(econ["os_automations"]))
    if value < used:
        raise ValueError(f"Уже используется {used}. Сначала освободи места.")
    caps = econ.setdefault("os_limit_caps", {})
    old = caps.get(key,cap)
    if old == value:
        return
    caps[key] = value
    audit(app, actor_id=actor,actor_role=resolve_os_role(actor,app.get_user_economy(actor),app),
          target_id=target,action="limit_change",old=old,new=value,reason=key)

# KUMAR OS 4.0 administrative facade; authorization remains centralized in roles.
def v4_system_overview(app):
    from kumar_os_analytics_v4 import snapshot
    return snapshot(app)

def v4_freeze(app, actor_id, target_econ, enabled=True):
    from kumar_os_admin_v4 import freeze
    return freeze(app, actor_id, target_econ, enabled)

def v4_clear_viruses(app, actor_id, target_econ):
    from kumar_os_admin_v4 import clear_viruses
    return clear_viruses(app, actor_id, target_econ)

def v4_grant_plan(app, actor_id, target_econ, plan):
    from kumar_os_admin_v4 import grant_plan
    return grant_plan(app, actor_id, target_econ, plan)
