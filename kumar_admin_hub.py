"""
Kumar OS — единый Admin Hub.

Все критические админ-действия проходят через серверную проверку прав
и пишутся в audit log. Бесплатная выдача доната не создаёт фиктивный платёж Stars.
"""
from __future__ import annotations

import time
from typing import Any

from kumar_identity import public_user, search_players, ensure_privacy
from kumar_os_audit import audit, list_audit, audit_count


DONATE_TIERS = {
    "support": {"title": "Support · 7 дней", "tier": 1, "days": 7, "daily_napas": 20000, "daily_authority": 500},
    "mecenat": {"title": "Меценат", "tier": 2, "days": 0, "daily_napas": 45000, "daily_authority": 700},
    "vip": {"title": "VIP Supporter", "tier": 3, "days": 0, "daily_napas": 75000, "daily_authority": 900},
    "legend": {"title": "Legend", "tier": 4, "days": 0, "daily_napas": 100000, "daily_authority": 1500},
}


class AdminError(Exception):
    def __init__(self, msg: str, status: int = 400):
        super().__init__(msg)
        self.status = status


def _require_admin(B, actor_id: int) -> dict:
    if not B.is_admin(int(actor_id)):
        raise AdminError("Доступ только администратору.", 403)
    return B.get_user_economy(int(actor_id))


def _require_owner(B, actor_id: int) -> None:
    if not B.is_owner(int(actor_id)):
        raise AdminError("Только OWNER.", 403)


def _log(B, actor_id: int, action: str, target_id: int | None = None, old=None, new=None, reason: str = "", result: str = "ok"):
    econ = B.get_user_economy(int(actor_id))
    role = "owner" if B.is_owner(int(actor_id)) else str(econ.get("role") or "admin")
    try:
        audit(
            B,
            actor_id=int(actor_id),
            actor_role=role,
            action=action,
            target_id=int(target_id) if target_id is not None else None,
            old=old,
            new=new,
            reason=reason,
            result=result,
        )
    except Exception:
        pass


def overview(B, actor_id: int) -> dict[str, Any]:
    _require_admin(B, actor_id)
    g = B.get_global_data()
    economy = g.get("economy") or {}
    donations = g.get("donations") or {}
    payments = list(donations.get("payments") or [])
    donors = donations.get("users") or {}
    total_stars = sum(int(x.get("stars", 0) or 0) for x in payments)
    real_donors = sum(1 for v in donors.values() if int((v or {}).get("total_stars", 0) or 0) > 0)
    players = sum(1 for uid, e in economy.items() if isinstance(e, dict) and str(uid).isdigit())
    admins = sum(
        1
        for uid, e in economy.items()
        if isinstance(e, dict) and str(uid).isdigit() and str(e.get("role") or "") in ("admin", "owner")
    )
    blocked = sum(1 for uid, e in economy.items() if isinstance(e, dict) and e.get("blocked"))
    by_product: dict[str, int] = {}
    for p in payments:
        pid = str(p.get("product") or "?")
        by_product[pid] = by_product.get(pid, 0) + int(p.get("stars", 0) or 0)
    return {
        "players": players,
        "admins": admins,
        "blocked": blocked,
        "total_stars": total_stars,
        "payments_count": len(payments),
        "donors_count": real_donors,
        "stars_by_product": by_product,
        "audit_count": audit_count(B),
        "free_grants": sum(int((v or {}).get("free_grants", 0) or 0) for v in donors.values()),
    }


def finance(B, actor_id: int) -> dict[str, Any]:
    _require_admin(B, actor_id)
    data = B.get_global_data().get("donations") or {}
    payments = list(data.get("payments") or [])
    users = data.get("users") or {}
    products = {k: v["title"] for k, v in DONATE_TIERS.items()}
    recent = []
    for item in reversed(payments[-50:]):
        uid = str(item.get("user_id", ""))
        donor = users.get(uid, {}) or {}
        recent.append({
            "user_id": int(uid) if uid.isdigit() else 0,
            "name": str(donor.get("name") or "Игрок")[:80],
            "product": products.get(str(item.get("product")), str(item.get("product", "?"))),
            "stars": int(item.get("stars", 0) or 0),
            "ts": float(item.get("ts", 0) or 0),
            "charge_id": str(item.get("charge_id", ""))[-12:],
            "free": bool(item.get("free")),
        })
    top = sorted(
        ((k, v) for k, v in users.items() if int((v or {}).get("total_stars", 0) or 0) > 0),
        key=lambda x: int(x[1].get("total_stars", 0) or 0),
        reverse=True,
    )[:30]
    donors = []
    for k, v in top:
        if not str(k).isdigit():
            continue
        donors.append({
            "user_id": int(k),
            "name": str(v.get("name") or "Игрок")[:80],
            "total_stars": int(v.get("total_stars", 0) or 0),
            "tier": int(v.get("tier", 0) or 0),
            "purchases": int(v.get("purchases", 0) or 0),
            "support_until": float(v.get("support_until", 0) or 0),
            "daily_rewards_claimed": int(v.get("daily_rewards_claimed", 0) or 0),
            "free_grants": int(v.get("free_grants", 0) or 0),
        })
    free_history = []
    for uid, v in users.items():
        if not str(uid).isdigit():
            continue
        fg = int((v or {}).get("free_grants", 0) or 0)
        if fg > 0:
            free_history.append({
                "user_id": int(uid),
                "name": str(v.get("name") or "Игрок")[:80],
                "free_grants": fg,
                "last_free_grant_ts": float(v.get("last_free_grant_ts", 0) or 0),
                "tier": int(v.get("tier", 0) or 0),
            })
    free_history.sort(key=lambda x: -x["last_free_grant_ts"])
    return {
        "total_stars": sum(int(x.get("stars", 0) or 0) for x in payments),
        "payments_count": len(payments),
        "donors_count": len(donors),
        "recent": recent,
        "donors": donors,
        "free_grants": free_history[:30],
        "note": "Подтверждённые платежи Stars. Бесплатные выдачи админом в free_grants, без фиктивных платежей.",
    }


def find_players(B, actor_id: int, q: str = "", page: int = 0, limit: int = 20) -> dict[str, Any]:
    _require_admin(B, actor_id)
    page = max(0, int(page))
    limit = min(50, max(5, int(limit)))
    q = (q or "").strip()
    if q:
        cards = search_players(B, q, viewer_id=actor_id, limit=200)
        # search_players hides private — admin should still see them via direct economy scan
        if len(cards) < 5:
            economy = B.get_global_data().get("economy") or {}
            ql = q.lower()
            extra = []
            for uid, e in economy.items():
                if not isinstance(e, dict) or not str(uid).isdigit():
                    continue
                nick = str(e.get("nickname") or e.get("name") or "").lower()
                if ql in nick or ql in str(uid):
                    extra.append(public_user(B, uid, viewer_id=actor_id, econ=e, include_private=True))
            seen = {c["id"] for c in cards}
            for c in extra:
                if c["id"] not in seen:
                    cards.append(c)
                    seen.add(c["id"])
    else:
        economy = B.get_global_data().get("economy") or {}
        cards = []
        for uid, e in economy.items():
            if isinstance(e, dict) and str(uid).isdigit():
                cards.append(public_user(B, uid, viewer_id=actor_id, econ=e, include_private=True))
        cards.sort(key=lambda c: (-int(c.get("authority") or 0), c.get("id") or 0))
    total = len(cards)
    start = page * limit
    chunk = cards[start : start + limit]
    # admin needs balances
    for c in chunk:
        try:
            e = B.get_user_economy(int(c["id"]))
            c["balance"] = int(e.get("balance", 0) or 0)
            c["blocked"] = bool(e.get("blocked"))
            c["god_mode"] = bool(e.get("god_mode"))
        except Exception:
            pass
    return {"players": chunk, "page": page, "limit": limit, "total": total, "has_next": start + limit < total}


def player_detail(B, actor_id: int, target_id: int) -> dict[str, Any]:
    _require_admin(B, actor_id)
    e = B.get_user_economy(int(target_id))
    card = public_user(B, target_id, viewer_id=actor_id, econ=e, include_private=True)
    card["balance"] = int(e.get("balance", 0) or 0)
    card["blocked"] = bool(e.get("blocked"))
    card["god_mode"] = bool(e.get("god_mode"))
    card["wanted"] = int(e.get("wanted", 0) or 0)
    card["items"] = list(e.get("items") or [])
    card["ledger"] = list(e.get("ledger") or [])[-30:][::-1]
    donor = (B.get_global_data().get("donations") or {}).get("users", {}).get(str(int(target_id)), {}) or {}
    card["donor_meta"] = {
        "total_stars": int(donor.get("total_stars", 0) or 0),
        "purchases": int(donor.get("purchases", 0) or 0),
        "free_grants": int(donor.get("free_grants", 0) or 0),
        "last_daily_reward_day": str(donor.get("last_daily_reward_day") or ""),
        "support_until": float(donor.get("support_until", 0) or 0),
    }
    ensure_privacy(e)
    card["privacy"] = dict(e.get("privacy") or {})
    return {"player": card}


def grant_role(B, actor_id: int, target_id: int, action: str) -> dict[str, Any]:
    _require_admin(B, actor_id)
    target_id = int(target_id)
    action = str(action or "").lower()
    te = B.get_user_economy(target_id)
    old = str(te.get("role") or "user")

    if action in ("grant_admin", "revoke_admin"):
        _require_owner(B, actor_id)
        if target_id == getattr(B, "OWNER_TELEGRAM_ID", 0) or B.is_owner(target_id):
            raise AdminError("Нельзя менять роль системного OWNER.", 403)
        if action == "grant_admin":
            te["role"] = "admin"
            if hasattr(B, "grant_admin"):
                B.grant_admin(target_id)
            _log(B, actor_id, "grant_admin", target_id, old=old, new="admin")
            try:
                B.notify_user(target_id, "🛡️ Тебе выдана роль <b>ADMIN</b>.")
            except Exception:
                pass
            try:
                from kumar_notify import notify_admin_event
                notify_admin_event(B, target_id, "role", "🛡️ Роль ADMIN", "Тебе выданы права администратора.")
            except Exception:
                pass
            return {"msg": f"ADMIN выдан {target_id}.", "kind": "win"}
        te["role"] = "user"
        g = B.get_global_data()
        if target_id in g.get("admins", []):
            g["admins"] = [x for x in g["admins"] if x != target_id]
        _log(B, actor_id, "revoke_admin", target_id, old=old, new="user")
        try:
            B.notify_user(target_id, "Роль ADMIN снята.")
        except Exception:
            pass
        return {"msg": f"ADMIN снят с {target_id}.", "kind": "ok"}

    if action in ("grant_vip", "grant_premium", "revoke_status"):
        old_st = str(te.get("status") or "none")
        if action == "grant_vip":
            te["status"] = "vip"
            note = "⭐ Тебе выдан статус <b>VIP</b>!"
        elif action == "grant_premium":
            te["status"] = "premium"
            note = "💎 Тебе выдан статус <b>PREMIUM</b>!"
        else:
            te["status"] = "none"
            note = "Статус привилегий снят."
        _log(B, actor_id, action, target_id, old=old_st, new=te["status"])
        try:
            B.notify_user(target_id, note)
        except Exception:
            pass
        return {"msg": f"Статус {target_id}: {te['status']}.", "kind": "ok"}

    raise AdminError("Неизвестное действие роли.")


def grant_resources(B, actor_id: int, target_id: int, *, balance_delta: int = 0, authority_delta: int = 0, reason: str = "") -> dict[str, Any]:
    _require_admin(B, actor_id)
    target_id = int(target_id)
    balance_delta = int(balance_delta or 0)
    authority_delta = int(authority_delta or 0)
    if abs(balance_delta) > 10_000_000 or abs(authority_delta) > 1_000_000:
        raise AdminError("Слишком большая сумма.")
    if balance_delta == 0 and authority_delta == 0:
        raise AdminError("Укажи сумму.")
    te = B.get_user_economy(target_id)
    old_b, old_a = int(te.get("balance", 0) or 0), int(te.get("authority", 0) or 0)
    now = time.time()
    try:
        now = B.now_local().timestamp()
    except Exception:
        pass
    label = (reason or f"Админ #{int(actor_id)}")[:80]
    # money via tx ledger
    try:
        from kumar_tx import credit, debit, TxError
        if balance_delta > 0:
            credit(te, balance_delta, reason=f"Админ: {label}", now=now)
        elif balance_delta < 0:
            debit(te, abs(balance_delta), reason=f"Админ: {label}", now=now, allow_partial=True)
    except Exception:
        te["balance"] = max(0, old_b + balance_delta)
    # authority + ledger entry
    te["authority"] = max(0, old_a + authority_delta)
    if authority_delta:
        try:
            from kumar_progression import entry, prepare
            prepare(te)
            entry(te, now, f"Админ auth: {label}", 0, authority_delta)
        except Exception:
            pass
    _log(
        B,
        actor_id,
        "grant_resources",
        target_id,
        old={"balance": old_b, "authority": old_a},
        new={"balance": int(te.get("balance", 0)), "authority": int(te.get("authority", 0))},
        reason=label,
    )
    parts = []
    if balance_delta:
        parts.append(f"{'+' if balance_delta > 0 else ''}{balance_delta} 🚬")
    if authority_delta:
        parts.append(f"{'+' if authority_delta > 0 else ''}{authority_delta} 🔥")
    try:
        B.notify_user(target_id, f"💰 Админ изменил ресурсы: <b>{', '.join(parts)}</b>")
    except Exception:
        pass
    try:
        from kumar_notify import notify_admin_event
        notify_admin_event(B, target_id, "resources", "💰 Изменение ресурсов", ", ".join(parts) if parts else label)
    except Exception:
        pass
    return {"msg": f"Баланс {te['balance']}, авторитет {te['authority']}.", "kind": "ok", "balance": te["balance"], "authority": te["authority"]}


def set_block(B, actor_id: int, target_id: int, blocked: bool, reason: str = "") -> dict[str, Any]:
    _require_admin(B, actor_id)
    target_id = int(target_id)
    if B.is_owner(target_id):
        raise AdminError("Нельзя блокировать OWNER.", 403)
    te = B.get_user_economy(target_id)
    old = bool(te.get("blocked"))
    te["blocked"] = bool(blocked)
    te["block_reason"] = str(reason or "")[:120] if blocked else ""
    _log(B, actor_id, "block" if blocked else "unblock", target_id, old=old, new=bool(blocked), reason=reason)
    try:
        if blocked:
            B.notify_user(target_id, "🚫 Аккаунт ограничен администрацией.")
        else:
            B.notify_user(target_id, "✅ Ограничения сняты.")
    except Exception:
        pass
    return {"msg": f"{'Заблокирован' if blocked else 'Разблокирован'} {target_id}.", "kind": "ok"}


def grant_donate(B, actor_id: int, target_id: int, product_id: str) -> dict[str, Any]:
    """Бесплатная выдача донат-уровня цели. Без фиктивного платежа Stars."""
    _require_admin(B, actor_id)
    target_id = int(target_id)
    product = DONATE_TIERS.get(str(product_id or ""))
    if not product:
        raise AdminError("Такого доната нет.")
    data = B.get_global_data().setdefault("donations", {"payments": [], "users": {}})
    users = data.setdefault("users", {})
    te = B.get_user_economy(target_id)
    donor = users.setdefault(str(target_id), {"total_stars": 0, "tier": 0, "name": str(te.get("nickname") or te.get("name") or "Игрок")})
    donor["name"] = str(te.get("nickname") or te.get("name") or donor.get("name") or "Игрок")
    old_tier = int(donor.get("tier", 0) or 0)
    tier = int(product["tier"])
    donor["tier"] = max(old_tier, tier)
    if int(product.get("days", 0)):
        donor["support_until"] = max(time.time(), float(donor.get("support_until", 0) or 0)) + int(product["days"]) * 86400
    donor["free_grants"] = int(donor.get("free_grants", 0) or 0) + 1
    donor["last_free_grant_ts"] = time.time()
    # optional first daily bonus once per day
    try:
        now = B.now_local()
        today = now.date().isoformat()
        if donor.get("last_daily_reward_day") != today:
            te["balance"] = int(te.get("balance", 0) or 0) + int(product["daily_napas"])
            te["authority"] = int(te.get("authority", 0) or 0) + int(product["daily_authority"])
            donor["last_daily_reward_day"] = today
            donor["last_daily_reward_ts"] = now.timestamp()
            donor["daily_rewards_claimed"] = int(donor.get("daily_rewards_claimed", 0) or 0) + 1
    except Exception:
        pass
    _log(B, actor_id, "donate_free", target_id, old=old_tier, new=donor["tier"], reason=product_id)
    try:
        B.notify_user(target_id, f"💎 Админ выдал донат: <b>{product['title']}</b> (без списания Stars).")
    except Exception:
        pass
    return {"msg": f"Выдано {product['title']} игроку {target_id}. Stars не списывались.", "kind": "win", "free": True}


def set_debuff(B, actor_id: int, target_id: int, text: str) -> dict[str, Any]:
    _require_admin(B, actor_id)
    target_id = int(target_id)
    te = B.get_user_economy(target_id)
    clean = "".join(ch for ch in str(text or "") if ord(ch) >= 32)[:40]
    old = str(te.get("temp_debuff") or "")
    te["temp_debuff"] = clean
    _log(B, actor_id, "set_debuff", target_id, old=old, new=clean)
    try:
        if clean:
            B.notify_user(target_id, f"🤡 Админ повесил титул: <b>{clean}</b>")
        else:
            B.notify_user(target_id, "Титул-прикол снят.")
    except Exception:
        pass
    return {"msg": "Титул-прикол обновлён.", "kind": "ok"}


def toggle_god(B, actor_id: int) -> dict[str, Any]:
    _require_admin(B, actor_id)
    me = B.get_user_economy(int(actor_id))
    me["god_mode"] = not bool(me.get("god_mode"))
    _log(B, actor_id, "toggle_god", actor_id, new=bool(me["god_mode"]))
    return {"msg": f"God Mode {'ВКЛ' if me['god_mode'] else 'ВЫКЛ'}.", "kind": "ok", "god_mode": me["god_mode"]}


def audit_feed(
    B,
    actor_id: int,
    *,
    limit: int = 30,
    target_id: int | None = None,
    actor_filter: int | None = None,
    action_prefix: str = "",
) -> dict[str, Any]:
    _require_admin(B, actor_id)
    rows = list_audit(
        B,
        limit=min(100, max(5, int(limit))),
        target_id=int(target_id) if target_id else None,
        actor_id=int(actor_filter) if actor_filter else None,
        action_prefix=str(action_prefix or ""),
    )
    return {"entries": rows, "total": audit_count(B), "filters": {
        "target_id": target_id, "actor_id": actor_filter, "action_prefix": action_prefix or "",
    }}


def player_history(B, actor_id: int, target_id: int, *, limit: int = 40) -> dict[str, Any]:
    """История начислений: ledger + донат-платежи + audit по цели."""
    _require_admin(B, actor_id)
    target_id = int(target_id)
    e = B.get_user_economy(target_id)
    ledger = list(e.get("ledger") or [])[-max(5, min(100, int(limit))):][::-1]
    donations = B.get_global_data().get("donations") or {}
    payments = [
        p for p in (donations.get("payments") or [])
        if str(p.get("user_id")) == str(target_id)
    ]
    payments = list(reversed(payments[-30:]))
    donor = (donations.get("users") or {}).get(str(target_id), {}) or {}
    admin_actions = list_audit(B, limit=40, target_id=target_id)
    return {
        "user_id": target_id,
        "ledger": ledger,
        "payments": payments,
        "donor": {
            "tier": int(donor.get("tier", 0) or 0),
            "total_stars": int(donor.get("total_stars", 0) or 0),
            "purchases": int(donor.get("purchases", 0) or 0),
            "free_grants": int(donor.get("free_grants", 0) or 0),
            "support_until": float(donor.get("support_until", 0) or 0),
            "last_daily_reward_day": str(donor.get("last_daily_reward_day") or ""),
            "daily_rewards_claimed": int(donor.get("daily_rewards_claimed", 0) or 0),
        },
        "admin_actions": admin_actions,
        "balance": int(e.get("balance", 0) or 0),
        "authority": int(e.get("authority", 0) or 0),
    }


def suspicious(B, actor_id: int) -> dict[str, Any]:
    """Грубые аномалии: крупные админ-выдачи, много free grants, отрицательные балансы."""
    _require_admin(B, actor_id)
    flags = []
    # audit large resource grants
    for e in list_audit(B, limit=200, action_prefix="grant_resources"):
        new = e.get("new") or {}
        old = e.get("old") or {}
        try:
            db = int(new.get("balance", 0)) - int(old.get("balance", 0))
            da = int(new.get("authority", 0)) - int(old.get("authority", 0))
        except Exception:
            continue
        if abs(db) >= 500_000 or abs(da) >= 50_000:
            flags.append({
                "type": "large_grant",
                "ts": e.get("ts"),
                "actor_id": e.get("actor_id"),
                "target_id": e.get("target_id"),
                "balance_delta": db,
                "authority_delta": da,
                "reason": e.get("reason"),
            })
    donors = (B.get_global_data().get("donations") or {}).get("users") or {}
    for uid, v in donors.items():
        if not str(uid).isdigit():
            continue
        fg = int((v or {}).get("free_grants", 0) or 0)
        stars = int((v or {}).get("total_stars", 0) or 0)
        if fg >= 5 and stars == 0:
            flags.append({"type": "many_free_grants", "user_id": int(uid), "free_grants": fg, "total_stars": stars})
    economy = B.get_global_data().get("economy") or {}
    for uid, e in economy.items():
        if not isinstance(e, dict) or not str(uid).isdigit():
            continue
        try:
            if int(e.get("balance", 0) or 0) < 0 or int(e.get("authority", 0) or 0) < 0:
                flags.append({"type": "negative_balance", "user_id": int(uid), "balance": e.get("balance"), "authority": e.get("authority")})
        except Exception:
            pass
    flags.sort(key=lambda x: -float(x.get("ts") or 0))
    return {"flags": flags[:50], "count": len(flags)}


# ---------------------------------------------------------------------------
# Social admin
# ---------------------------------------------------------------------------

def social_overview(B, actor_id: int) -> dict[str, Any]:
    """Агрегированная статистика социальной сети."""
    _require_admin(B, actor_id)
    from kumar_os_roles import has_permission
    econ = B.get_user_economy(int(actor_id))
    if not (B.is_owner(int(actor_id)) or has_permission(int(actor_id), econ, "social_stats", B)):
        raise AdminError("Нет права social_stats.", 403)

    g = B.get_global_data()
    economy = g.get("economy") or {}
    users = sum(1 for u, e in economy.items() if isinstance(e, dict) and str(u).isdigit())
    kr = g.get("kumreddit") or {}
    posts = kr.get("posts") or []
    active_posts = [p for p in posts if not p.get("hidden") and not p.get("generated")]
    reports = [r for r in (kr.get("reports") or []) if r.get("status") == "pending"]

    social = g.get("social") or {}
    messenger = social.get("messenger") or {}
    convs = messenger.get("conversations") or {}
    msg_count = sum(len(v) for v in (messenger.get("messages") or {}).values() if isinstance(v, list))
    communities = social.get("communities") or {}
    community_items = [c for c in (communities.get("items") or {}).values() if not c.get("deleted")]
    moments = social.get("moments") or {}
    now = time.time()
    active_stories = sum(1 for s in (moments.get("items") or {}).values() if float(s.get("expires_ts") or 0) > now)

    day_ago = now - 86400
    posts_24h = sum(1 for p in active_posts if float(p.get("created") or 0) > day_ago)
    social_users_banned = sum(1 for e in economy.values() if isinstance(e, dict) and isinstance(e.get("social_ban"), dict))
    msgs_24h = 0
    for bucket in (messenger.get("messages") or {}).values():
        if not isinstance(bucket, list):
            continue
        msgs_24h += sum(1 for m in bucket if float(m.get("created") or 0) > day_ago and not m.get("deleted"))

    blocks = social.get("blocks") or {}
    block_edges = sum(len(v) for v in blocks.values() if isinstance(v, list))
    friendships = social.get("friendships") or {}
    friend_edges = sum(len(v) for v in friendships.values() if isinstance(v, list)) // 2

    # XP totals
    total_xp = 0
    leveled = 0
    for e in economy.values():
        if not isinstance(e, dict):
            continue
        xp = int(e.get("social_xp") or 0)
        total_xp += xp
        if xp > 0:
            leveled += 1

    return {
        "users": users,
        "posts": len(active_posts),
        "posts_24h": posts_24h,
        "messages": msg_count,
        "messages_24h": msgs_24h,
        "conversations": len(convs),
        "communities": len(community_items),
        "active_stories": active_stories,
        "pending_reports": len(reports),
        "social_banned_users": social_users_banned,
        "blocks": block_edges,
        "friendships": friend_edges,
        "users_with_xp": leveled,
        "total_social_xp": total_xp,
        "ok": True,
    }


def _require_social(B, actor_id: int, action: str) -> dict:
    """Серверная RBAC-проверка social-действия (админ, владелец или модератор с нужным правом)."""
    from kumar_os_roles import can_social
    econ = B.get_user_economy(int(actor_id))
    if not can_social(int(actor_id), action, econ=econ, app=B):
        raise AdminError("Недостаточно прав.", 403)
    return econ


def social_reports(B, actor_id: int, *, limit: int = 50) -> dict[str, Any]:
    _require_social(B, actor_id, "view_reports")

    kr = B.get_global_data().get("kumreddit") or {}
    reports = list(kr.get("reports") or [])
    pending = [r for r in reports if r.get("status") == "pending"]
    pending.sort(key=lambda r: -float(r.get("ts") or r.get("created") or 0))
    out = []
    for r in pending[: max(1, min(100, limit))]:
        entry = dict(r)
        try:
            if r.get("reporter") and str(r.get("reporter")).startswith("p:"):
                entry["reporter_user"] = public_user(B, int(str(r["reporter"])[2:]), viewer_id=actor_id)
            if r.get("target") and str(r.get("target")).startswith("p:"):
                entry["target_user"] = public_user(B, int(str(r["target"])[2:]), viewer_id=actor_id)
        except Exception:
            pass
        out.append(entry)
    return {"reports": out, "count": len(pending), "ok": True}


def social_resolve_report(B, actor_id: int, report_id: str, decision: str, reason: str = "") -> dict[str, Any]:
    _require_admin(B, actor_id)
    from kumar_os_roles import has_permission, can_social
    econ = B.get_user_economy(int(actor_id))
    if not can_social(int(actor_id), "resolve_report", econ=econ, app=B):
        raise AdminError("Нет права модерации.", 403)

    decision = str(decision or "").lower()
    if decision not in ("remove", "dismiss"):
        raise AdminError("decision: remove | dismiss")

    from kumar_social import Kumreddit
    kr = Kumreddit(B)
    # reuse existing moderate action
    try:
        kr.act(int(actor_id), "moderate", {"report": report_id, "decision": decision})
    except Exception as e:
        raise AdminError(str(e)) from e

    _log(B, actor_id, "social_resolve_report", reason=f"{decision}:{reason}", new={"report": report_id, "decision": decision})
    return {"ok": True, "report": report_id, "decision": decision}


def social_blocks(B, actor_id: int, *, limit: int = 50) -> dict[str, Any]:
    _require_admin(B, actor_id)
    social = B.get_global_data().get("social") or {}
    blocks = social.get("blocks") or {}
    edges = []
    for a, lst in blocks.items():
        if not isinstance(lst, list):
            continue
        for b in lst:
            edges.append({
                "from": public_user(B, int(a), viewer_id=actor_id) if str(a).isdigit() else {"id": a},
                "to": public_user(B, int(b), viewer_id=actor_id) if str(b).isdigit() else {"id": b},
            })
            if len(edges) >= limit:
                break
        if len(edges) >= limit:
            break
    return {"blocks": edges, "ok": True}


def social_communities_admin(B, actor_id: int, *, limit: int = 40) -> dict[str, Any]:
    _require_admin(B, actor_id)
    from kumar_os_roles import has_permission
    econ = B.get_user_economy(int(actor_id))
    if not (B.is_owner(int(actor_id)) or has_permission(int(actor_id), econ, "social_communities", B) or has_permission(int(actor_id), econ, "social_stats", B)):
        raise AdminError("Нет права.", 403)

    c = (B.get_global_data().get("social") or {}).get("communities") or {}
    items = c.get("items") or {}
    members = c.get("members") or {}
    out = []
    for cid, item in items.items():
        if item.get("deleted"):
            continue
        out.append({
            "id": cid,
            "title": item.get("title"),
            "slug": item.get("slug"),
            "public": item.get("public", True),
            "owner": item.get("owner"),
            "members_count": len(members.get(cid) or {}),
            "created_ts": item.get("created_ts"),
        })
    out.sort(key=lambda x: -int(x.get("members_count") or 0))
    return {"communities": out[:limit], "ok": True}


def social_force_delete_community(B, actor_id: int, cid: str, reason: str = "") -> dict[str, Any]:
    _require_admin(B, actor_id)
    from kumar_os_roles import has_permission
    econ = B.get_user_economy(int(actor_id))
    if not (B.is_owner(int(actor_id)) or has_permission(int(actor_id), econ, "social_communities", B)):
        raise AdminError("Нет права social_communities.", 403)

    c = (B.get_global_data().get("social") or {}).get("communities") or {}
    item = (c.get("items") or {}).get(cid)
    if not item or item.get("deleted"):
        raise AdminError("Сообщество не найдено.", 404)
    item["deleted"] = True
    slug = item.get("slug")
    if slug:
        (c.get("slug_index") or {}).pop(slug, None)
    _log(B, actor_id, "social_delete_community", reason=reason, new={"id": cid, "title": item.get("title")})
    return {"ok": True, "deleted": cid}


def social_moderation_log(B, actor_id: int, *, limit: int = 50) -> dict[str, Any]:
    _require_admin(B, actor_id)
    entries = list_audit(B, limit=200)
    social_actions = [
        e for e in entries
        if str(e.get("action") or "").startswith("social_")
        or str(e.get("action") or "") in ("moderate", "resolve_report", "platform_ban")
    ]
    return {"entries": social_actions[: max(1, min(100, limit))], "ok": True}


# ---------------------------------------------------------------------------
# Social moderation: ban / moderator role / hide post (всё пишется в audit log)
# ---------------------------------------------------------------------------

def _target_econ(B, target_id: int) -> dict:
    tid = int(target_id)
    if str(tid) not in (B.get_global_data().get("economy") or {}):
        raise AdminError("Пользователь не найден.", 404)
    return B.get_user_economy(tid)


def social_ban_user(B, actor_id: int, target_id: int, hours: float = 0, reason: str = "") -> dict[str, Any]:
    """Платформенный бан social-функций. hours=0 — бессрочно. Админов/владельца банить нельзя."""
    _require_social(B, actor_id, "platform_ban")
    from kumar_os_roles import resolve_os_role, ROLE_USER, ROLE_MODERATOR
    tid, aid = int(target_id), int(actor_id)
    if tid == aid:
        raise AdminError("Нельзя банить себя.")
    tecon = _target_econ(B, tid)
    if resolve_os_role(tid, tecon, B) not in (ROLE_USER, ROLE_MODERATOR):
        raise AdminError("Нельзя забанить администратора или владельца.", 403)
    hours = max(0.0, min(24 * 365.0, float(hours or 0)))
    reason = " ".join(str(reason or "").split())[:200]
    now = time.time()
    tecon["social_ban"] = {"until": now + hours * 3600 if hours else 0, "reason": reason, "by": aid, "ts": now}
    _log(B, aid, "social_ban", target_id=tid, new=tecon["social_ban"], reason=reason)
    try:
        from kumar_notify import notify_admin_event
        notify_admin_event(B, tid, "block", "Ограничение social-функций", reason or "Нарушение правил.")
    except Exception:
        pass
    return {"ok": True, "target": tid, "until": tecon["social_ban"]["until"]}


def social_unban_user(B, actor_id: int, target_id: int, reason: str = "") -> dict[str, Any]:
    _require_social(B, actor_id, "platform_unban")
    tecon = _target_econ(B, target_id)
    old = tecon.pop("social_ban", None)
    _log(B, int(actor_id), "social_unban", target_id=int(target_id), old=old, reason=str(reason or "")[:200])
    return {"ok": True, "target": int(target_id), "was_banned": bool(old)}


def social_set_moderator(B, actor_id: int, target_id: int, enabled: bool, reason: str = "") -> dict[str, Any]:
    """Назначить/снять модератора. Только OWNER, только сервер; на админов не влияет."""
    _require_social(B, actor_id, "set_moderator")
    from kumar_os_roles import resolve_os_role, ROLE_USER, ROLE_MODERATOR
    tid = int(target_id)
    tecon = _target_econ(B, tid)
    cur = resolve_os_role(tid, tecon, B)
    if cur not in (ROLE_USER, ROLE_MODERATOR):
        raise AdminError("Роль администратора/владельца менять здесь нельзя.", 403)
    tecon["role"] = ROLE_MODERATOR if enabled else "user"
    _log(B, int(actor_id), "social_set_moderator", target_id=tid, old=cur, new=tecon["role"], reason=str(reason or "")[:200])
    return {"ok": True, "target": tid, "role": tecon["role"]}


def social_hide_post(B, actor_id: int, post_id: str, hidden: bool = True, reason: str = "") -> dict[str, Any]:
    _require_social(B, actor_id, "hide_post")
    posts = (B.get_global_data().get("kumreddit") or {}).get("posts") or []
    post = next((p for p in posts if p.get("id") == post_id), None)
    if not post:
        raise AdminError("Пост не найден.", 404)
    post["hidden"] = bool(hidden)
    author = str(post.get("author") or "")
    _log(B, int(actor_id), "social_hide_post" if hidden else "social_unhide_post",
         target_id=int(author[2:]) if author.startswith("p:") and author[2:].isdigit() else None,
         new={"post": post_id}, reason=str(reason or "")[:200])
    return {"ok": True, "post": post_id, "hidden": bool(hidden)}


def social_bans(B, actor_id: int, *, limit: int = 50) -> dict[str, Any]:
    """Платформенные баны (social_ban) — для очереди модерации."""
    _require_social(B, actor_id, "view_reports")
    from kumar_os_roles import social_ban_info
    out = []
    for uid_s, e in (B.get_global_data().get("economy") or {}).items():
        if isinstance(e, dict) and str(uid_s).isdigit():
            ban = social_ban_info(e)
            if ban:
                out.append({"user": public_user(B, int(uid_s), viewer_id=actor_id), **ban})
    out.sort(key=lambda x: -float(x.get("ts") or 0))
    return {"bans": out[: max(1, min(100, limit))], "ok": True}
