"""Persistent audit log for KUMAR OS admin actions.

Stored in LONG_TERM_MEMORY["_global"]["os_audit"] via host get_global_data().
"""
from __future__ import annotations

import time
from typing import Any

MAX_AUDIT = 500


def _bucket(app) -> list:
    g = app.get_global_data()
    log = g.get("os_audit")
    if not isinstance(log, list):
        log = []
        g["os_audit"] = log
    return log


def audit(
    app,
    *,
    actor_id: int,
    actor_role: str,
    action: str,
    target_id: int | None = None,
    old: Any = None,
    new: Any = None,
    reason: str = "",
    result: str = "ok",
) -> dict:
    entry = {
        "ts": time.time(),
        "actor_id": int(actor_id),
        "actor_role": str(actor_role)[:20],
        "action": str(action)[:80],
        "target_id": int(target_id) if target_id is not None else None,
        "old": _safe(old),
        "new": _safe(new),
        "reason": str(reason or "")[:120],
        "result": str(result)[:40],
    }
    log = _bucket(app)
    log.append(entry)
    if len(log) > MAX_AUDIT:
        del log[:-MAX_AUDIT]
    return entry


def _safe(v: Any) -> Any:
    if v is None or isinstance(v, (str, int, float, bool)):
        return v
    if isinstance(v, dict):
        return {str(k)[:40]: _safe(val) for k, val in list(v.items())[:20]}
    if isinstance(v, (list, tuple)):
        return [_safe(x) for x in list(v)[:20]]
    return str(v)[:80]


def list_audit(
    app,
    *,
    limit: int = 20,
    offset: int = 0,
    actor_id: int | None = None,
    target_id: int | None = None,
    action_prefix: str = "",
    on_date: str = "",
) -> list[dict]:
    log = list(_bucket(app))
    if actor_id is not None:
        log = [e for e in log if e.get("actor_id") == int(actor_id)]
    if target_id is not None:
        log = [e for e in log if e.get("target_id") == int(target_id)]
    if action_prefix:
        log = [e for e in log if str(e.get("action", "")).startswith(action_prefix)]
    if on_date:
        from datetime import datetime, timezone
        log=[e for e in log if datetime.fromtimestamp(e["ts"],timezone.utc).date().isoformat()==on_date]
    log.reverse()  # newest first
    return log[offset : offset + limit]


def audit_count(app) -> int:
    return len(_bucket(app))
