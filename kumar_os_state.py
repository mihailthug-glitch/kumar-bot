"""Versioned personal preferences, private inbox, and observed usage."""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import datetime, timezone
from uuid import uuid4

from kumar_os_plans import MODULES, can_use_module, profile_limits

VERSION = "3.0"
CATEGORIES = {"system": "Система", "plan": "Тариф", "admin": "Администрация",
              "module": "Модули", "error": "Ошибки", "automation": "Автоматизации",
              "security": "Безопасность"}
QUICK = {"ai": "ИИ-центр", "chat_analytics:7": "Чаты", "autos": "Сценарии",
         "accounts": "Аккаунт", "modules": "Модули", "backup": "Копия",
         "inbox": "Уведомления", "stats": "Статистика"}
STYLES = {"short": "Ответь в одном-двух предложениях.", "detailed": "Дай подробный структурированный ответ."}


def notify(econ, category, message):
    settings = econ.get("os_settings") or {}
    if category not in CATEGORIES:
        raise ValueError("Неизвестная категория")
    vital = category in ("security", "system")
    if not vital and (not settings.get("notify_os", True) or category in settings.get("muted", [])):
        return
    items = econ.setdefault("os_inbox", [])
    items.append({"id": uuid4().hex[:12], "category": category, "text": str(message)[:500],
                  "ts": time.time(), "read": False})
    optional = [item for item in items if item["category"] not in ("security", "system")]
    if len(optional) > 100:
        items.remove(optional[0])


def observe(econ, module, success=True):
    stats = econ.setdefault("os_metrics", {})
    entry = stats.setdefault(module, {"ok": 0, "errors": 0, "days": {}})
    entry["ok" if success else "errors"] += 1
    entry["last"] = time.time()
    if success:
        entry["last_ok"] = entry["last"]
    day = datetime.now(timezone.utc).date().isoformat()
    days = entry["days"]
    days[day] = days.get(day, 0) + 1
    for old in sorted(days)[:-30]:
        del days[old]


def model_order(econ, candidates, last=None):
    models = list(dict.fromkeys(candidates))
    if not models:
        return []
    settings = econ.get("os_settings") or {}
    advanced = profile_limits(econ).get("model_select")
    preferred = settings.get("primary_model") if advanced else None
    first = preferred if preferred in models else last if last in models else models[0]
    if advanced and not settings.get("auto_failover", True):
        return [first]
    backup = settings.get("backup_model") if advanced else None
    others = [m for m in models if m != first]
    return [first] + ([backup] if backup in others else others[:1])


def _preferences(econ):
    s = econ.get("os_settings") or {}
    return {"compact_mode": bool(s.get("compact_mode")), "notify_os": bool(s.get("notify_os", True)),
            "memory_enabled": bool(s.get("memory_enabled", True)),
            "ai_style": s.get("ai_style") if s.get("ai_style") in STYLES else "default",
            "muted": [k for k in CATEGORIES if k not in ("security", "system") and k in s.get("muted", [])],
            "favorites": [k for k in QUICK if k in econ.get("os_favorites", [])][:4],
            "modules": [k for k in MODULES if (econ.get("os_modules") or {}).get(k)]}


def _digest(payload):
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def create_backup(econ, uid):
    payload = {"version": 1, "uid": int(uid), "created": time.time(), "prefs": _preferences(econ)}
    econ["os_backup"] = {"data": payload, "checksum": _digest(payload)}
    return payload["created"]


def verify_backup(econ, uid):
    backup = econ.get("os_backup") or {}
    data = backup.get("data") or {}
    if (data.get("version") != 1 or data.get("uid") != int(uid)
            or not hmac.compare_digest(_digest(data), str(backup.get("checksum", "")))):
        raise ValueError("Копия повреждена или принадлежит другому профилю.")
    return data


def restore_backup(econ, uid):
    p = verify_backup(econ, uid)["prefs"]
    plan = econ["os_plan"]
    enabled = [m for m in p["modules"] if can_use_module(plan, m)][:profile_limits(econ)["max_modules_on"]]
    econ["os_modules"].update({m: m in enabled for m in MODULES})
    econ["os_favorites"] = [k for k in p["favorites"] if k in QUICK][:4]
    for key in ("compact_mode", "notify_os", "memory_enabled", "ai_style", "muted"):
        econ["os_settings"][key] = p[key]

# KUMAR OS 4.0 resource state API (kept here as the public state facade).
from kumar_os_v4_state import (
    ensure_v4_fields, battery_level, spend_battery, charge_battery,
    set_cpu_load, push_notification, record_event,
)
