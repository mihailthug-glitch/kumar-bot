"""Админка Кумаргорода (этап 7b).

Доступ: все администраторы (роль admin) и OWNER — через B.is_admin().
Каждое изменение пишется в общий audit log (kumar_admin_hub._log).
Сервер проверяет роль сам; user_id из запроса никогда не используется как право доступа.
"""
from __future__ import annotations

import kumar_evolution as E
from kumar_admin_hub import AdminError, _log, _require_admin, audit_feed


def _actor_econ(B, actor_id: int) -> dict:
    return _require_admin(B, int(actor_id))


def overview(B, actor_id: int, st: dict, now: float) -> dict:
    _actor_econ(B, actor_id)
    cur = int(now // E.WEEK)
    buildings = []
    for bid, d in E.CATALOG.items():
        b = st["buildings"][bid]
        m = E.cost_mult(st, bid)
        buildings.append({
            "id": bid, "name": d["name"], "emoji": d["emoji"], "category": d["category"],
            "mandatory": d["mandatory"], "level": b["level"], "progress": b["progress"],
            "owner_id": b.get("owner_id"), "disabled": bool(b.get("disabled")),
            "cost_mult": m,
            "restore_cost": E.stage_cost(bid, 0, m),
            "next_stage_cost": E.stage_cost(bid, b["level"], m) if b["level"] < E.MAX_LEVEL else 0,
            "buy_price": E.purchase_price(bid, max(b["level"], 1), m),
        })
    def plan_row(week):
        tpl = E.template_for_week(st, week)
        rec = (st.get("events") or {}).get(f"{tpl['id']}:{week}") or {}
        return {"week": week, "template_id": tpl["id"], "title": tpl["title"],
                "planned": str(week) in (st.get("event_plan") or {}),
                "has_participants": bool(rec.get("progress") or rec.get("claimed")),
                "can_change": week > cur or (week == cur and not (rec.get("progress") or rec.get("claimed")))}
    return {
        "treasury": int(st.get("treasury", 0)),
        "city_level": E.city_level(st), "city_name": E.city_name(E.city_level(st)),
        "treasury_share": E.SHARE_TREASURY,
        "cost_mult_min": E.COST_MULT_MIN, "cost_mult_max": E.COST_MULT_MAX,
        "buildings": buildings,
        "events": [plan_row(cur), plan_row(cur + 1)],
        "templates": [{"id": t["id"], "title": t["title"], "kind": t["kind"]} for t in E.EVENT_TEMPLATES],
        "history": E.event_history(st, now),
        "audience": len(E.audience(st)),
        "treasury_stats": treasury_stats(st, now),
        "treasury_log": list(reversed(st.get("treasury_log", [])))[:40],
        "city": city_block(st),
        "actions": _actions(B, actor_id),
        "news": list(reversed(st.get("news", [])))[:30],
    }


def treasury_stats(st: dict, now: float) -> dict:
    log = st.get("treasury_log", [])
    def window(sec):
        rows = [r for r in log if now - r["ts"] <= sec]
        inc = sum(r["delta"] for r in rows if r["delta"] > 0)
        out = -sum(r["delta"] for r in rows if r["delta"] < 0)
        return {"in": inc, "out": out}
    d1, d7 = window(86400), window(7 * 86400)
    oldest = min((r["ts"] for r in log), default=None)
    return {"balance": int(st.get("treasury", 0)), "in_24h": d1["in"], "out_24h": d1["out"],
            "in_7d": d7["in"], "out_7d": d7["out"],
            "covers_days": round((now - oldest) / 86400, 1) if oldest else 0,
            "log_truncated": len(log) >= E.TREASURY_LOG_MAX}


def city_block(st: dict) -> dict:
    lvl = E.city_level(st)
    plan = E.next_city_plan(st)
    mandatory = []
    for bid in E.MANDATORY:
        b = st["buildings"][bid]
        mandatory.append({"id": bid, "name": E.CATALOG[bid]["name"], "emoji": E.CATALOG[bid]["emoji"],
                          "level": b["level"], "disabled": bool(b.get("disabled"))})
    return {"level": lvl, "name": E.city_name(lvl), "max_level": E.MAX_LEVEL,
            "names": E.CITY_NAMES, "next": plan, "mandatory": mandatory}


def _actions(B, actor_id: int) -> list[dict]:
    try:
        rows = audit_feed(B, int(actor_id), limit=30, action_prefix="evolution_")["entries"]
    except AdminError:
        return []
    return rows


def set_cost(B, actor_id: int, st: dict, bid: str, mult, reason: str = "") -> dict:
    _actor_econ(B, actor_id)
    try:
        r = E.set_cost_mult(st, bid, mult)
    except E.EvolutionError as e:
        raise AdminError(str(e), 400) from e
    _log(B, actor_id, "evolution_cost", None, old={"bid": bid, "mult": r["old"]},
         new={"bid": bid, "mult": r["new"]}, reason=reason)
    return r


def set_building_disabled(B, actor_id: int, st: dict, bid: str, disabled: bool, now: float, reason: str = "") -> dict:
    _actor_econ(B, actor_id)
    try:
        r = E.set_disabled(st, bid, disabled, now)
    except E.EvolutionError as e:
        raise AdminError(str(e), 400) from e
    _log(B, actor_id, "evolution_building", None, old={"bid": bid, "disabled": r["old"]},
         new={"bid": bid, "disabled": r["new"]}, reason=reason)
    return r


def set_event(B, actor_id: int, st: dict, template_id: str, week: int, now: float, reason: str = "") -> dict:
    _actor_econ(B, actor_id)
    try:
        r = E.set_event_plan(st, template_id, int(week), now)
    except E.EvolutionError as e:
        raise AdminError(str(e), 400) from e
    _log(B, actor_id, "evolution_event", None, old=None,
         new={"week": r["week"], "template": r["template_id"]}, reason=reason)
    return r
