"""Мини-апп Кумара: API + раздача страницы. Использует игровую логику из bot.py."""
from __future__ import annotations

import asyncio
import gzip
import hashlib
import inspect
import hmac
import html as _html
import json
import os
import random
import re
import secrets
import time
import uuid
from collections import defaultdict, deque
from kumar_social import Kumreddit, generate_hour
from kumar_gameplay import Gameplay, RuleError
from kumar_fun import DistrictFun, lucky_find, news, COLLECTIBLES
from kumar_progression import sync, THEMES, BADGES, upgrade_business
from kumar_contacts import Contacts, NPCS, garage, vehicle, maloy_active
from kumar_warehouse import Warehouse, WarehouseError, WarehouseRoom
from kumar_lg_room import (ROLE_SWEEP, ROLE_CONVEYOR, SWAP_SECONDS, LOAD_SECONDS,
                           LOAD_REWARD, CONVEYOR, CONVEYOR_RADIUS)
from kumar_rooms import GAMES as ROOM_GAMES, capacity as ROOM_CAPACITY
from kumar_economy import zamut_authority, zamut_profit, EXTRA_ITEMS
import kumar_newyear_event as NY
import kumar_live as LIVE
import kumar_moves as KM
import kumar_slots as SL
import kumar_city_life as CL
import kumar_world as KW
import kumar_world_economy as KWE
import kumar_world_rewards as KWR
import kumar_world_home as KWH
import kumar_world_presence as KWP
import kumar_world_jobs as KWJ
import kumar_world_realtime as RT
import kumar_world_interiors as KWI
import kumar_world_services as KWServices
import kumar_world_store as KWS
import kumar_world_update12 as KW12
from kumar_evolution import CATALOG as E_CATALOG

CRASH_WAIT_MAX = 20              # сек: долгий запрос Crash не дольше (Render режет около 25 с)
import kumar_fire as FR
import kumar_fair as FA
import kumar_notify as NTF
from kumar_tx import debit as _tx_debit, credit as _tx_credit, TxError
import kumar_durak as DU
import kumar_music as MU
from kumar_economy import (KEBAB_SHOP_PRICE, REPAIR_PRICE, ADS_PRICE, ZAMUT_REWARD, GREEN_MULTIPLIER, daily_reward, daily_reward_final, capped_percent, reserve_zamut, net_shop_yield)

from types import SimpleNamespace
from urllib.parse import parse_qsl, urlsplit

HTML_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kumar_app.html")

SHOP_ITEMS = {
    "bat": (500, "🏏", "Складная бита", "+1% к победе в дуэлях (51%)"),
    "bulik": (1000, "🌬", "Булик", "Шанс находа на замуте 85%"),
    "flashlight": (6500, "🔦", "Фонарик", "Шанс находа на замуте 89%"),
    "glock": (20000, "🔫", "Glock", "Отстрел от копов на замуте (60%)"),
    "bmw_e39": (30000, "🚘", "BMW E39", "Замут за 2 секунды, +40 авторитета за успех"),
    "boomer": (50000, "🖤", "Бумер", "Замут за 1 секунду, +60 авторитета за успех"),
    "house": (50000, "🏡", "Дом на районе", "+5 000 авторитета навсегда"),
}
SHOP_ITEMS.update(EXTRA_ITEMS)
KEBAB_PRICE = 15
_TAG = re.compile(r"<[^>]+>")


def plain(text: str) -> str:
    return _html.unescape(_TAG.sub("", text or "")).strip()


def validate_init_data(init_data: str, bot_token: str, max_age: int = 86400, now: float | None = None):
    """Проверка подписи Telegram WebApp initData. Возвращает dict пользователя или None."""
    if not init_data or not bot_token:
        return None
    parsed_pairs = parse_qsl(init_data, keep_blank_values=True)
    # Duplicate fields make signature interpretation ambiguous across parsers.
    if len({key for key, _ in parsed_pairs}) != len(parsed_pairs):
        return None
    pairs = dict(parsed_pairs)
    got = pairs.pop("hash", None)
    if not got:
        return None
    check = "\n".join(f"{k}={pairs[k]}" for k in sorted(pairs))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    calc = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calc, got):
        return None
    now = time.time() if now is None else now
    try:
        age = now - int(pairs.get("auth_date", "0"))
        user = json.loads(pairs.get("user", ""))
        int(user["id"])
    except (ValueError, KeyError, TypeError):
        return None
    return user if -300 <= age <= max_age else None


SAVE_DEBOUNCE = 1.0          # секунд: частота фонового сохранения памяти
ACCRUE_EVERY = 15.0          # секунд: как часто пересчитывать кебабные точки для всех игроков
_SAVE = {"task": None, "dirty": False, "reason": None}
_ACCRUE = {"ts": 0.0}


class ApiError(Exception):
    def __init__(self, msg, status=400):
        super().__init__(msg)
        self.status = status


def _int(v, lo=None, hi=None) -> int:
    if isinstance(v, bool) or not isinstance(v, (int, str)) or (isinstance(v, str) and not re.fullmatch(r"\s*-?\d{1,12}\s*", v)):
        raise ApiError("Нужно целое число.")
    n = int(v)
    if (lo is not None and n < lo) or (hi is not None and n > hi):
        raise ApiError("Число вне допустимых границ.")
    return n


class KumarWebApi:
    def __init__(self, B, *, world_enabled=False):
        self.B = B
        self.world_enabled = bool(world_enabled)
        self.purchase_previews = {}
        self.live_director = LIVE.DIRECTOR
        self._presence_save_task = None
        self._rating_cache = {"ts": 0.0, "payload": None}
        self._district_cache = {"ts": 0.0, "payload": None}

    # ---------- Kumar Donate / Telegram Stars ----------
    DONATE_PRODUCTS = {
        "support": {"title": "Support · 7 дней", "stars": 25, "days": 7, "tier": 1, "daily_napas": 20000, "daily_authority": 500},
        "mecenat": {"title": "Меценат", "stars": 100, "days": 0, "tier": 2, "daily_napas": 45000, "daily_authority": 700},
        "vip": {"title": "VIP Supporter", "stars": 250, "days": 0, "tier": 3, "daily_napas": 75000, "daily_authority": 900},
        "legend": {"title": "Legend", "stars": 500, "days": 0, "tier": 4, "daily_napas": 100000, "daily_authority": 1500},
    }

    async def get_donate(self, tg, _):
        data = self.B.get_global_data().setdefault("donations", {"payments": [], "users": {}})
        uid = str(int(tg["id"]))
        user = data.setdefault("users", {}).get(uid, {})
        top = sorted(((k, v) for k, v in data.get("users", {}).items() if int(v.get("total_stars", 0) or 0) > 0), key=lambda x: int(x[1].get("total_stars", 0)), reverse=True)[:10]
        return {"products": [{"id": k, **v} for k, v in self.DONATE_PRODUCTS.items()],
                "is_admin": bool(self.B.is_admin(int(tg["id"]))),
                "is_owner": bool(self.B.is_owner(int(tg["id"]))),
                "my": user, "top": [{"user_id": int(k), "name": str(v.get("name") or "Игрок"), "total_stars": int(v.get("total_stars", 0)), "tier": int(v.get("tier", 0))} for k,v in top]}

    async def get_admin_donations(self, tg, _):
        uid = int(tg["id"])
        if not self.B.is_admin(uid):
            raise ApiError("Доступ только администратору.", 403)
        data = self.B.get_global_data().get("donations", {})
        payments = list(data.get("payments", []))
        users = data.get("users", {})
        total = sum(int(x.get("stars", 0) or 0) for x in payments)
        real_donors = {k: v for k, v in users.items() if int(v.get("total_stars", 0) or 0) > 0}
        products = {k: v["title"] for k, v in self.DONATE_PRODUCTS.items()}
        recent = []
        for item in reversed(payments[-50:]):
            user_id = str(item.get("user_id", ""))
            donor = users.get(user_id, {})
            recent.append({
                "user_id": int(user_id) if user_id.isdigit() else 0,
                "name": str(donor.get("name") or "Игрок")[:80],
                "product": products.get(str(item.get("product")), str(item.get("product", "?"))),
                "stars": int(item.get("stars", 0) or 0),
                "ts": float(item.get("ts", 0) or 0),
                "charge_id": str(item.get("charge_id", ""))[-12:],
            })
        top = sorted(real_donors.items(), key=lambda x: int(x[1].get("total_stars", 0) or 0), reverse=True)[:30]
        donors = [{"user_id": int(k), "name": str(v.get("name") or "Игрок")[:80],
                   "total_stars": int(v.get("total_stars", 0) or 0),
                   "tier": int(v.get("tier", 0) or 0), "purchases": int(v.get("purchases", 0) or 0),
                   "support_until": float(v.get("support_until", 0) or 0),
                   "daily_rewards_claimed": int(v.get("daily_rewards_claimed", 0) or 0),
                   "last_daily_reward_day": str(v.get("last_daily_reward_day", ""))}
                  for k, v in top if str(k).isdigit()]
        return {"total_stars": total, "payments_count": len(payments),
                "donors_count": len(real_donors), "recent": recent, "donors": donors,
                "note": "Сумма подтверждённых платежей Kumar Donate; это не live-баланс Telegram Stars."}

    async def act_donate_free(self, tg, body):
        """Админская выдача донат-уровня без Stars и без фиктивного платежа.
        target (optional) — Telegram ID игрока; по умолчанию себе (совместимость)."""
        from kumar_admin_hub import grant_donate, AdminError
        uid = int(tg["id"])
        target = body.get("target") or body.get("user_id") or uid
        try:
            target_id = int(target)
        except (TypeError, ValueError):
            raise ApiError("Неверный target.")
        product_id = str(body.get("product") or "")
        try:
            result = grant_donate(self.B, uid, target_id, product_id)
        except AdminError as e:
            raise ApiError(str(e), getattr(e, "status", 400)) from e
        await self.B.save_memory_to_storage(reason="Админская бесплатная выдача Kumar Donate")
        return result

    async def act_donate_invoice(self, tg, body):
        product_id = str(body.get("product") or "")
        product = self.DONATE_PRODUCTS.get(product_id)
        if not product:
            raise ApiError("Такого доната нет.")
        uid = int(tg["id"])
        payload = f"kumar_donate:{product_id}:{uid}:{uuid.uuid4().hex[:16]}"
        try:
            await self.B.bot.send_invoice(
                chat_id=uid, title=product["title"],
                description="Поддержка разработки Kumar и эксклюзивные привилегии.",
                payload=payload, currency="XTR", prices=[__import__("aiogram.types", fromlist=["LabeledPrice"]).LabeledPrice(label=product["title"], amount=product["stars"])],
                provider_token="")
        except Exception as exc:
            print(f"[donate] invoice error for {uid}: {exc!r}")
            raise ApiError("Не удалось отправить счёт. Сначала открой @KNapasovich_bot и нажми /start, затем повтори покупку.")
        return {"msg": "Счёт отправлен в личный чат с ботом. Оплати его там."}

    # ---------- общее ----------
    def _econ(self, tg):
        return self.B.get_user_economy(int(tg["id"]), str(tg.get("first_name") or ""))

    def _user(self, tg):
        return SimpleNamespace(id=int(tg["id"]), first_name=str(tg.get("first_name") or ""))

    async def _save(self):
        caller=inspect.currentframe().f_back.f_code.co_name
        reason={'act_pay':'Перевод','act_zamut':'Замут','act_police':'Полиция','act_casino':'Казино','act_buy':'Покупка в магазине','act_business':'Кебабная','act_free':'Ежедневный подгон','act_gameplay':'Бригада / питомец / игроки','act_admin':'Администратор','act_admin_panel':'Администратор','act_market_buy':'Чёрный рынок','act_warehouse':'Склад Кумара','act_lg':'LG подметание'}.get(caller,'Игровая операция')
        # Сохранение не держит ответ игроку: помечаем «грязно» и сохраняем в фоне (см. _flush_save).
        _SAVE["reason"] = reason
        _SAVE["dirty"] = True
        task = _SAVE.get("task")
        if task is None or task.done():
            _SAVE["task"] = asyncio.create_task(self._flush_save())

    async def _flush_save(self):
        """Фоновое сохранение: не чаще раза в SAVE_DEBOUNCE секунд, объединяет правки.
        Если во время сохранения пришли новые изменения, сохранение повторяется."""
        while True:
            await asyncio.sleep(SAVE_DEBOUNCE)
            _SAVE["dirty"] = False
            try:
                await self.B.save_memory_to_storage(reason=_SAVE.get("reason") or "Игровая операция")
            except Exception as e:
                print(f"[webapp] фоновое сохранение: {e!r}")
            if not _SAVE["dirty"]:
                break

    def _badges(self, econ):
        B, items = self.B, econ.get("items", [])
        out = ["🥙"] if B.has_kebab_shop(econ) else []
        out += ["🏡"] if "house" in items else []
        out += ["🖤"] if "boomer" in items else (["🚘"] if "bmw_e39" in items else [])
        out += ["🔫"] if "glock" in items else []
        out += ["🔦"] if "flashlight" in items else (["🌬"] if "bulik" in items else [])
        out += ["🏏"] if "bat" in items else []
        out += [v[1] for k,v in EXTRA_ITEMS.items() if k in items]
        out += [f"🚘 {c['name']} · {c['rarity']}" for c in econ.get("cars", [])]
        out += [name for key,name in COLLECTIBLES.items() if econ.get("collectibles",{}).get(key,0)]
        if econ.get("court_wins",0):out.append("⚖️ Победитель суда")
        return out

    def _clan_brief(self, clan):
        if not clan:
            return None
        from kumar_clan_brand import badge, description
        return {"badge":badge(clan),"description":description(clan),"id": clan["id"], "name": str(clan.get("name", "")), "emoji": clan.get("emoji") or "🏴",
                "members": len(clan.get("members", [])), "authority": int(clan.get("authority", 0)),
                "balance": int(clan.get("balance", 0))}

    def snapshot(self, tg) -> dict:
        from kumar_identity import public_user, ensure_privacy
        B = self.B
        uid, econ = int(tg["id"]), self._econ(tg)
        identity = public_user(B, uid, viewer_id=uid, econ=econ, include_private=True)
        donor_tier = int(identity.get("donor_tier") or 0)
        Contacts(B).settle(uid)
        now = B.now_local().timestamp()
        econ["last_active_ts"] = now
        ensure_privacy(econ)
        auth, items = int(econ.get("authority", 0)), list(econ.get("items", []))
        cur = max(t for t, _ in B.TITLE_THRESHOLDS if t <= auth)
        nxt = next(((t, n) for t, n in B.TITLE_THRESHOLDS if t > auth), None)
        pet = B._pet_defaults(econ)
        quest = B.get_or_refresh_quest(econ)
        ks = None
        if B.has_kebab_shop(econ):
            biz = econ["kebab_shop"]
            gn, ga = B.get_kebab_owner_hourly_yield(biz)
            sauce_until = max([b for a,b in biz.get('sauce_windows',[]) if a <= now < b] or [0])
            ks = {"sauce_until":sauce_until, "level":biz.get("level",1), "napas": gn, "auth": ga, "bonus": B.get_kebab_shop_bonus_pct(biz), "worker_id": biz.get("worker_id"), "wage_napas": biz.get("wage_napas",0), "wage_auth":biz.get("wage_auth",0), "repaired":biz.get("repaired",False), "ads":biz.get("ads",False)}
        last_free = float(econ.get("last_free_ts", 0) or 0)
        police = next((k for k, v in B.POLICE_ENCOUNTERS.items() if v.get("user_id") == uid), None)
        chance = min(95, B.get_zamut_win_chance(items, econ) + B._pet_bonus(pet))
        return {
            "garage": garage(econ), "active_car": (vehicle(econ) or {}).get("id", "walk"), "maloy_active": maloy_active(econ, now),
            "ledger": econ.get("ledger",[])[-100:][::-1], "profile_theme":econ.get("profile_theme","default"), "themes":THEMES, "earned_badges":[BADGES[i] for i,(t,_) in enumerate(B.TITLE_THRESHOLDS[1:]) if t in econ.get("title_claims",[])], "is_admin": identity.get("is_admin"), "is_owner": identity.get("is_owner"), "id": uid, "name": identity.get("name") or B.get_player_name(self._user(tg)), "username": str(tg.get("username") or identity.get("username") or ""), "nickname": str(econ.get("nickname") or ""),
            "donor_tier": donor_tier,
            "donor_support_until": float(identity.get("support_until") or 0),
            "donor_theme": identity.get("donor_theme") or "default",
            "donor_label": identity.get("donor_label") or "",
            "status": identity.get("status") or "none", "role": identity.get("role") or "user",
            "custom_title": identity.get("custom_title") or "", "limited_title": identity.get("limited_title") or "", "live_title": identity.get("live_title") or "", "temp_debuff": identity.get("temp_debuff") or "",
            "newyear": NY.view(econ), "ultra": bool(identity.get("ultra")),
            "miniapp_seen_ts": identity.get("miniapp_seen_ts"), "clan_badge":identity.get("clan_badge"),
            "god_mode": bool(econ.get("god_mode")), "wanted": int(econ.get("wanted", 0) or 0),
            "balance": int(econ.get("balance", 0)), "authority": auth, "kebabs": int(econ.get("kebabs", 0)),
            "reputation": int(econ.get("reputation", 0)), "items": items, "badges": self._badges(econ),
            "title": B.get_title(auth), "title_next": nxt[1] if nxt else None,
            "title_pct": 100 if not nxt else int((auth - cur) * 100 / (nxt[0] - cur)),
            "title_left": 0 if not nxt else nxt[0] - auth,
            "titles": [[t, n] for t, n in B.TITLE_THRESHOLDS],
            "clan": self._clan_brief(B.get_clan(econ.get("clan_id"))),
            "free_ts": last_free + 86400, "now": now,
            "quest": quest, "event": None, "kebab_shop": ks, "police": police,
            "pet": {"name": str(pet["name"]), "level": int(pet["level"]), "xp": int(pet["xp"]),
                    "xp_need": int(pet["level"]) * 50, "hunger": int(pet["hunger"]), "bonus": B._pet_bonus(pet)},
            "zamut": {"chance": chance, "wait": B.get_zamut_wait_seconds(items, econ), "authority": zamut_authority(items, econ), "cost": 60, "ready_ts": econ.get("zamut_ready_ts", 0), "reward_min": zamut_profit(ZAMUT_REWARD[0], econ), "reward_max": zamut_profit(ZAMUT_REWARD[1], econ), "car": vehicle(econ)},
            "shop": [{"id": k, "price": v[0], "emoji": v[1], "title": v[2], "desc": v[3], "owned": k in items}
                     for k, v in SHOP_ITEMS.items()],
            "has_kebab_shop": B.has_kebab_shop(econ), "kebab_shop_price": KEBAB_SHOP_PRICE,
            "priv": B.privilege_multipliers(econ),
            "privacy": dict(econ.get("privacy") or {}),
            "identity": identity,
            "unread_notifications": __import__("kumar_notify", fromlist=["unread_count"]).unread_count(B, uid),
            "notify_prefs": __import__("kumar_notify", fromlist=["ensure_prefs"]).ensure_prefs(econ),
            "gold_rain": (lambda r: {"amount": int(r.get("amount",0)), "ts": float(r.get("ts",0))} if r and time.time()-float(r.get("ts",0))<3600 and str(uid) not in r.get("claimed",{}) else None)(B.get_global_data().get("gold_rain")),
        }

    async def act_ultra_agent_qa(self,tg,body):
        from kumar_ultra_qa import live, QAError
        try:
            return {"qa": await live(self.B,int(tg["id"]),body)}
        except PermissionError as exc:
            raise ApiError(str(exc),403) from exc
        except QAError as exc:
            raise ApiError(str(exc)) from exc

    async def act_newyear_preview(self, tg, body):
        from kumar_newyear_preview import handle, PreviewError
        try:
            return handle(int(tg["id"]), self.B.OWNER_TELEGRAM_ID, body)
        except PermissionError as exc:
            raise ApiError(str(exc),403) from exc
        except (PreviewError, NY.EventError) as exc:
            raise ApiError(str(exc)) from exc

    async def act_ultra_agent(self, tg, body):
        from kumar_ultra_agent import AGENT, AgentError
        uid = int(tg["id"])
        action = body.get("action")
        try:
            if action in ("enable", "disable"):
                return {"access": await AGENT.set_access(self.B, uid, action == "enable", confirm=body.get("confirm"))}
            if action == "plan":
                result = await AGENT.plan(self.B, uid, body.get("instruction"))
            elif action == "execute":
                if body.get("confirm") is not True:
                    raise AgentError("Подтверди точный план перед запуском.")
                result = await AGENT.execute(self.B, uid, body.get("plan_id"))
            elif action == "status":
                result = AGENT.status(self.B, uid, body.get("plan_id"))
            elif action == "cancel":
                result = AGENT.cancel(self.B, uid, body.get("plan_id"))
            else:
                raise AgentError("Неизвестное действие.")
            return {"agent": result}
        except AgentError as exc:
            raise ApiError(str(exc)) from exc
        except Exception as exc:
            print(f"[Ultra Agent] {type(exc).__name__}", flush=True)
            raise ApiError("Агент или Telegram сейчас недоступны. Проверь подключение.", 503) from exc

    async def act_newyear(self, tg, body):
        econ = self._econ(tg)
        try:
            result = NY.play(econ, str(body.get("action", "")))
        except NY.EventError as exc:
            raise ApiError(str(exc)) from exc
        # Acknowledging a spoon requires a durable fenced save.
        await self.B.save_memory_to_storage(force=True, reason="Новогоднее оливье")
        return result

    async def get_warehouse(self, tg, _):
        economy = self._econ(tg)
        return Warehouse(self.B).view(int(tg["id"]), economy)

    async def act_warehouse(self, tg, body):
        economy = self._econ(tg)
        action = str(body.get("action", ""))
        try:
            result = Warehouse(self.B).act(int(tg["id"]), economy, action, str(body.get("order_id", "")), body.get("x"), body.get("z"))
        except WarehouseError as exc:
            raise ApiError(str(exc)) from exc
        if action != "move":
            await self._save()
        result.update(Warehouse(self.B).view(int(tg["id"]), economy))
        return result

    # ---------- Кумаргород (Kumar Evolution, этап 1) ----------
    def _evo(self):
        import kumar_evolution as E
        import kumar_evolution_npc as NPC
        now = self.B.now_local().timestamp()
        st = E.ensure_state(self.B.get_global_data(), now)
        return E, st, now

    def _evo_accrue(self, E, st, now):
        from kumar_tx import credit, credit_auth
        def pay(uid, napas, auth, reason):
            econ = self.B.get_user_economy(int(uid))
            if napas:
                credit(econ, napas, reason=reason, now=now)
            if auth:
                credit_auth(econ, auth)
        return E.accrue(st, now, pay)

    def _evo_name(self, uid):
        # ник с титулом (VIP, Legend, Admin и т.д.) — как в остальном Kumar
        try:
            name = self.B.resolve_user_display_name(str(uid), with_prefix=True)
        except TypeError:
            name = self.B.resolve_user_display_name(str(uid))
        return _html.escape(str(name))

    def _evo_leaders(self, E, st):
        lb = E.leaderboards(st)
        for row in lb["investors"] + lb["owners"]:
            row["name"] = self._evo_name(row["id"])
        lb["mayor"] = CL.mayor_row(st, self.B.now_local().timestamp(), self._evo_name)
        return lb

    def _evo_weekly(self, E, st):
        rows = E.weekly_top(st, self.B.now_local().timestamp())
        for row in rows:
            row["name"] = self._evo_name(row["id"])
        return rows

    def _evo_payload(self, E, st, uid):
        import kumar_evolution_npc as NPC
        lvl = E.city_level(st)
        return {
            "city_level": lvl, "city_name": E.city_name(lvl), "max_level": E.MAX_LEVEL,
            "treasury": int(st.get("treasury", 0)),
            "plan": E.next_city_plan(st),
            "portfolio": E.portfolio(st, uid),
            "event": E.event_view(st, uid, self.B.now_local().timestamp()),
            "achievements": E.achievements(st, uid),
            "weekly": self._evo_weekly(E, st),
            "npcs": NPC.catalog(),
            "npc_generic": [[m, t] for m, t in NPC.GENERIC_BY_LEVEL],
            "leaders": self._evo_leaders(E, st),
            "news": list(reversed(st.get("news", [])))[:30],
            "buildings": [E.building_view(st, bid, uid) for bid in E.CATALOG],
        }

    async def get_evolution(self, tg, _):
        E, st, now = self._evo()
        uid = int(tg["id"])
        acc = self._evo_accrue(E, st, now)
        if acc["hours"]:
            await self._save()
        return {"ok": True, **self._evo_payload(E, st, uid)}

    async def act_evolution(self, tg, body):
        E, st, now = self._evo()
        uid = int(tg["id"])
        econ = self._econ(tg)
        action = str(body.get("action") or "")
        bid = str(body.get("building") or "")
        req_id = str(body.get("req_id") or "")[:64]
        self._evo_accrue(E, st, now)
        lvl_before = E.city_level(st)

        def debit_cb(amount):
            from kumar_tx import debit
            return debit(econ, amount, reason=f"Кумаргород: {bid}", now=now)
        try:
            if action == "invest":
                r = E.invest(st, uid, bid, body.get("amount"), now, debit_cb, req_id)
                if r.get("duplicate"):
                    return {"ok": True, "msg": "Этот вклад уже учтён.", "kind": "ok", **self._evo_payload(E, st, uid)}
                msg = (f"🏗️ Вложено {r['accepted']} напасов" +
                       (f" · {E.CATALOG[bid]['name']} теперь уровень {r['level']}!" if r.get("completed") else ""))
                if r.get("returned"):
                    msg += f" · лишние {r['returned']} остались у тебя"
            elif action == "buy":
                r = E.buy(st, uid, bid, now, debit_cb, req_id)
                msg = f"🔑 Ты купил: {E.CATALOG[bid]['name']} за {r['price']} напасов"
            elif action == "claim_event":
                pay = E.claim_event(st, uid, now)
                from kumar_tx import credit
                credit(econ, pay, reason="Кумаргород: событие", now=now)
                msg = f"🎁 Награда события: +{pay} напасов из казны города"
            elif action == "sell":
                price = body.get("price")
                r = E.list_for_sale(st, uid, bid, None if price in (None, "", 0) else price, now)
                msg = ("🏷️ Выставлено на продажу за " + str(r["sale_price"]) + " напасов") if r["sale_price"] else "Снято с продажи"
            elif action == "buy_listed":
                def credit_cb(seller_uid, amount):
                    from kumar_tx import credit
                    credit(self.B.get_user_economy(int(seller_uid)), amount,
                           reason=f"Кумаргород: продажа {bid}", now=now)
                r = E.buy_from_owner(st, uid, bid, now, debit_cb, credit_cb, req_id)
                if r.get("duplicate"):
                    return {"ok": True, "msg": "Эта покупка уже учтена.", "kind": "ok", **self._evo_payload(E, st, uid)}
                msg = f"🔑 Ты купил у игрока: {E.CATALOG[bid]['name']} за {r['price']} напасов"
            else:
                raise ApiError("Неизвестное действие города.")
        except E.EvolutionError as e:
            raise ApiError(str(e)) from e
        except ValueError as e:               # TxError: не хватает напасов
            raise ApiError(str(e)) from e
        lvl_after = E.city_level(st)
        if lvl_after > lvl_before:
            await self._evo_announce(E, st, "evolution_level", f"🏙️ Город: {E.city_name(lvl_after)}",
                                     f"Город поднялся до уровня {lvl_after}.", f"city:{lvl_after}", tg=True)
        await self._save()
        return {"ok": True, "msg": msg, "kind": "win", **self._evo_payload(E, st, uid)}

    async def _evo_announce(self, E, st, kind, title, text, ref, tg=False):
        """Уведомить участников города: инбокс в приложении и (опционально) Telegram.
        Дедуп по kind|ref|title в kumar_notify не даёт повторной отправки при перезапуске."""
        import asyncio
        from kumar_notify import push
        users = E.audience(st)[:500]
        for uid in users:
            try:
                push(self.B, uid, kind=kind, title=title, text=text, ref=ref)
            except Exception:
                pass
        if not tg or not getattr(self.B, "bot", None):
            return
        for uid in users[:100]:
            try:
                await asyncio.wait_for(self.B.bot.send_message(chat_id=uid, text=f"{title}\n{text}"), timeout=3)
            except Exception:
                pass
            await asyncio.sleep(0.05)

    async def get_evolution_admin(self, tg, _):
        from kumar_evolution_admin import overview
        from kumar_admin_hub import AdminError
        E, st, now = self._evo()
        try:
            data = overview(self.B, int(tg["id"]), st, now)
        except AdminError as e:
            raise ApiError(str(e), getattr(e, "status", 403)) from e
        return {"ok": True, **data}

    async def act_evolution_admin(self, tg, body):
        from kumar_evolution_admin import overview, set_cost, set_building_disabled, set_event
        from kumar_admin_hub import AdminError
        E, st, now = self._evo()
        actor = int(tg["id"])
        action = str(body.get("action") or "")
        reason = str(body.get("reason") or "")[:200]
        try:
            if action == "cost":
                set_cost(self.B, actor, st, str(body.get("building") or ""), body.get("mult"), reason)
                msg = "Стоимость здания обновлена."
            elif action == "disable":
                set_building_disabled(self.B, actor, st, str(body.get("building") or ""),
                                      bool(body.get("disabled")), now, reason)
                msg = "Здание отключено." if body.get("disabled") else "Здание включено."
            elif action == "event":
                week = int(body.get("week") or 0) or int(now // E.WEEK)
                r = set_event(self.B, actor, st, str(body.get("template_id") or ""), week, now, reason)
                if week > int(now // E.WEEK):
                    await self._evo_announce(E, st, "evolution_event", f"📅 Новое событие: {r['title']}",
                                             "Оно пойдёт на следующей неделе. Загляни в город.",
                                             f"plan:{week}:{r['template_id']}", tg=True)
                msg = f"Событие назначено: {r['title']}"
            else:
                raise ApiError("Неизвестное действие админки города.")
        except AdminError as e:
            raise ApiError(str(e), getattr(e, "status", 400)) from e
        await self._save()
        return {"ok": True, "msg": msg, **overview(self.B, actor, st, now)}

    # ---------- чтение ----------
    async def get_kumreddit(self, tg, _):
        self._econ(tg)
        await generate_hour(self.B)
        return Kumreddit(self.B).view(int(tg['id']))

    async def act_kumreddit(self, tg, body):
        self._econ(tg)
        uid = int(tg['id'])
        game = Kumreddit(self.B)
        try:
            page = body.get('page',0)
            if isinstance(page,bool) or not isinstance(page,int) or not 0<=page<=100000: raise RuleError('Неверная страница.')
            if body.get('mode','mixed') not in ('mixed','following','day','week','authors','moderation'): raise RuleError('Неизвестная лента.')
            if body.get('mode')=='moderation' and not self.B.is_admin(uid): raise RuleError('Только для админов.')
            if body.get('section','posts') not in ('posts','wall','following','followers'): raise RuleError('Неизвестный раздел профиля.')
            if body.get('view_target'): game.account(str(body['view_target']))
            if body.get('post_id'):
                detail = game.post(str(body['post_id']))
                if detail.get('hidden') and detail['author']!='p:'+str(uid) and not self.B.is_admin(uid): raise RuleError('Пост на проверке.')
            if body.get('action') in ('view','profile'): await generate_hour(self.B)
            target = game.act(uid, str(body.get('action','')), body)
            result = game.view(uid, str(body.get('view_target') or target), mode=str(body.get('mode','mixed')),
                               page=body.get('page',0), section=str(body.get('section','posts')), pid='' if body.get('action')=='delete' else str(body.get('post_id') or ''),
                               search=str(body.get('search') or '')[:40])
        except RuleError as exc:
            raise ApiError(str(exc)) from exc
        await self.B.save_memory_to_storage(reason='Kumreddit')
        return {'msg': 'Готово.' if body.get('action') != 'profile' else '', 'social': result}

    async def get_contacts(self, tg, _):
        return Contacts(self.B).view(int(tg['id']))

    async def act_contacts(self, tg, body):
        uid = int(tg['id'])
        try:
            msg = Contacts(self.B).act(uid, str(body.get('npc', '')), str(body.get('action', '')), body)
        except RuleError as exc:
            raise ApiError(str(exc)) from exc
        await self.B.save_memory_to_storage(reason='Контакты: ' + NPCS[str(body['npc'])]['name'])
        return {'msg': msg, 'npc': Contacts(self.B).view(uid)}

    async def _flush_miniapp_presence(self):
        # At most one extra batched snapshot per minute for the whole server,
        # independent of the number of people actively opening the Mini App.
        await asyncio.sleep(60)
        await self._save()

    async def get_me(self, tg, _):
        from kumar_identity import record_miniapp_presence
        # The authenticated Mini App heartbeat, not Telegram chat messages
        # or a client-supplied timestamp, updates coarse last-visit presence.
        if record_miniapp_presence(self._econ(tg), time.time()):
            task = self._presence_save_task
            if task is None or task.done():
                self._presence_save_task = asyncio.create_task(self._flush_miniapp_presence())
        if self.B.accrue_kebab_shops():
            await self._save()
        me = self.snapshot(tg)
        return {"me": me}

    async def get_os(self, tg, _):
        """KUMAR OS snapshot for mini-app."""
        from kumar_os_core import (
            ensure_os_fields, get_plan, get_stats_summary, get_settings,
            get_history, get_purchase_log, has_os_access,
        )
        from kumar_os_modules import list_module_cards, model_snapshot, account_summary
        from kumar_os_plans import PLAN_LABELS, PRO_PRICE, profile_limits, TRIGGERS, CONDITIONS, ACTIONS

        from kumar_os_access import unavailable
        from kumar_os_roles import resolve_os_role
        uid = int(tg["id"])
        econ = self._econ(tg)
        ensure_os_fields(econ, uid)
        if tg.get("username"):
            econ["os_username"] = str(tg.get("username"))[:64]
        if econ.get("os_decoy_active"):
            return {"os": {"version":"4.1","role":"guest","plan":"free","plan_label":"KUMAR GUEST","balance":0,"pro_price":PRO_PRICE if 'PRO_PRICE' in locals() else 0,"limits":{},"modules":[],"stats":{},"settings":{"notify_os":False,"compact_mode":True},"history":[],"automations":[],"notifications":[],"metrics":{},"features":{},"catalog":{"triggers":{},"conditions":{},"actions":{}},"purchase_log":[],"models":{},"account":{"connected":False,"enabled":False},"name":"Guest","v4":{"battery":100,"cpu":1,"viruses":[],"apps":[],"installed_apps":["settings","app_store"],"modes":{"stealth":False,"defense":False,"power_save":False},"theme":"kumar_dark","frozen":False,"notifications":[],"vault":{"configured":True,"balance":0,"notes_count":0},"rules":[],"themes":{}}}}
        from kumar_os_v4_state import battery_level, set_cpu_load
        from kumar_os_modules_v4 import catalog_for, THEMES
        current_battery = battery_level(econ)
        if current_battery <= 15 and not econ.get("os_low_battery_fired"):
            econ["os_low_battery_fired"] = True
            try:
                from kumar_os_automations_v4 import dispatch_event
                await dispatch_event(self.B, uid, "on_battery_low", int(current_battery))
            except Exception: pass
        elif current_battery > 20:
            econ["os_low_battery_fired"] = False
        from kumar_os_v4_state import battery_cap, today_uses
        from kumar_os_crypto import snapshot as crypto_snapshot
        v4 = {"battery": current_battery, "cpu": set_cpu_load(econ),
              "viruses": list(econ.get("os_viruses", [])),
              "apps": catalog_for(econ), "installed_apps": list(econ.get("os_app_order", [])),
              "modes": dict(econ.get("os_modes", {})), "theme": econ.get("os_theme", "kumar_dark"),
              "frozen": bool(econ.get("os_frozen")), "notifications": list(econ.get("os_notifications", []))[-30:][::-1],
              "vault": {"configured": bool((econ.get("os_vault") or {}).get("pin_hash")),
                        "balance": int((econ.get("os_vault") or {}).get("balance", 0)),
                        "notes_count": len((econ.get("os_vault") or {}).get("notes", []))},
              "rules": list(econ.get("os_automations_v4", [])), "themes": {k:v for k,v in THEMES.items() if k != "aurora_ultra" or time.time() >= NY.START},
              "shortcuts": list(econ.get("os_custom_shortcuts", [])), "sound": bool(econ.get("os_ui_sounds", True)),
              "battery_cap": battery_cap(econ), "battery_2": bool(econ.get("os_battery_2")),
              "daily_uses": today_uses(econ), "crypto": crypto_snapshot(econ)}
        from kumar_os_missions import snapshot as mission_snapshot
        from kumar_os_arena import snapshot as arena_snapshot
        v4["missions"] = mission_snapshot(econ)
        v4["arena"] = arena_snapshot(econ)
        blocked = unavailable(self.B,uid,"web_snapshot")
        if blocked:
            raise ApiError(blocked,503)
        plan = get_plan(econ, uid)
        cards = list_module_cards(econ, uid)
        stats = get_stats_summary(econ)
        settings = get_settings(econ)
        hist = get_history(econ, limit=12)
        autos = econ.get("os_automations") or []
        # sanitize autos for JSON
        safe_autos = []
        for a in autos:
            safe_autos.append({
                "id": a.get("id"),
                "name": a.get("name"),
                "enabled": bool(a.get("enabled")),
                "runs": int(a.get("runs") or 0),
                "trigger": a.get("trigger") if isinstance(a.get("trigger"), dict) else {"type": str(a.get("trigger") or ""), "value": ""},
                "condition": a.get("condition") if isinstance(a.get("condition"), dict) else {"type": "always", "value": ""},
                "action": a.get("action") if isinstance(a.get("action"), dict) else {"type": "notify", "value": str(a.get("action") or "")},
            })
        await self.B.save_memory_to_storage(reason="Kumar OS 4.1 snapshot")
        return {
            "os": {
                "version": "4.1", "role": resolve_os_role(uid,econ,self.B),
                "notifications": econ["os_inbox"][-50:][::-1], "metrics": econ["os_metrics"],
                "plan": plan,
                "ultra_agent_enabled": __import__("kumar_ultra_agent").AGENT.access_enabled(self.B, uid),
                "plan_label": PLAN_LABELS.get(plan, plan),
                "plan_ts": float(econ.get("os_plan_ts") or 0),
                "balance": int(econ.get("balance") or 0),
                "pro_price": PRO_PRICE,
                "limits": profile_limits(econ),
                "modules": cards,
                "stats": stats,
                "settings": settings,
                "history": hist,
                "automations": safe_autos,
                "purchase_log": get_purchase_log(econ, limit=8),
                "models": model_snapshot(self.B),
                "account": account_summary(self.B, uid),
                "features": {
                    "advanced_ai": has_os_access(econ, "advanced_ai", uid),
                    "automation_builder": has_os_access(econ, "automation_builder", uid),
                    "extended_stats": has_os_access(econ, "extended_stats", uid),
                },
                "catalog": {
                    "triggers": TRIGGERS,
                    "conditions": CONDITIONS,
                    "actions": ACTIONS,
                },
                "v4": v4,
                "name": (econ.get("nickname") or tg.get("first_name") or "User"),
            }
        }

    async def act_os(self, tg, body):
        """Mutations for KUMAR OS from mini-app."""
        from kumar_os_core import (
            ensure_os_fields, get_plan, set_module, update_setting,
            purchase_pro, PurchaseError, has_os_access,
            add_automation, toggle_automation, delete_automation,
            record_automation_run, log_action,
        )
        from kumar_os_plans import PLAN_PRO, PLAN_FREE, PRO_PRICE

        from kumar_os_access import unavailable
        from kumar_os_roles import resolve_os_role
        uid = int(tg["id"])
        econ = self._econ(tg)
        ensure_os_fields(econ, uid)
        action = str(body.get("action") or "")
        if action.startswith("v4_"):
            return await self._act_os_v4(tg, body, econ, uid, action)

        blocked = unavailable(self.B,uid,action)
        if blocked:
            raise ApiError(blocked,503)
        if action.startswith("auto_") and action not in ("auto_del",):
            from kumar_os_core import check_module
            if not check_module(econ,"autopilot"):
                raise ApiError("Включи AutoPilot на тарифе PRO или ULTRA.",403)
        if action in ("read_notifications","delete_notification","read_notification"):
            items = econ["os_inbox"]
            for item in list(items):
                if action == "read_notifications" or item["id"] == body.get("id"):
                    if action == "delete_notification":
                        items.remove(item)
                    else:
                        item["read"] = True
            return {"msg":"Уведомления обновлены."}
        if action == "toggle_module":
            mid = str(body.get("module") or "")
            enable = body.get("enable")
            if type(enable) is not bool:
                raise ApiError("Неверное значение переключателя.")
            ok, msg = set_module(econ, mid, enable,uid)
            if not ok:
                raise ApiError(msg)
            return {"msg": "Модуль обновлён"}

        if action == "set":
            key = str(body.get("key") or "")
            value = body.get("value")
            if key in ("primary_model","backup_model") and value not in getattr(self.B,"ACTIVE_MODELS",[]):
                raise ApiError("Модель больше не доступна.")
            ok, msg = update_setting(econ, key, value)
            if not ok:
                raise ApiError(msg)
            return {"msg": "Сохранено"}

        if action == "preview_pro":
            from secrets import token_urlsafe
            if get_plan(econ, uid) != PLAN_FREE or int(econ.get("balance") or 0)<PRO_PRICE:
                raise ApiError("Проверь текущий тариф и баланс.")
            token = token_urlsafe(12)
            self.purchase_previews[uid]=(token,time.monotonic()+180)
            return {"token":token,"price":PRO_PRICE}
        if action == "buy_pro":
            preview=self.purchase_previews.get(uid)
            if not preview or preview[0]!=body.get("token") or time.monotonic()>preview[1]:
                raise ApiError("Открой новый предпросмотр покупки.")
            del self.purchase_previews[uid]
            try:
                result = await purchase_pro(uid, econ)
            except PurchaseError as e:
                raise ApiError(str(e)) from e
            return {"msg": f"PRO активирован. Списано {result['price']:,}", "purchase": result}

        if action == "auto_add":
            if not has_os_access(econ, "automation_builder", uid):
                raise ApiError("Нужен PRO")
            ok, msg = add_automation(
                econ,
                str(body.get("name") or "Сценарий"),
                trigger_type=str(body.get("trigger_type") or "manual"),
                trigger_value=str(body.get("trigger_value") or ""),
                condition_type=str(body.get("condition_type") or "always"),
                condition_value=str(body.get("condition_value") or ""),
                action_type=str(body.get("action_type") or "notify"),
                action_value=str(body.get("action_value") or ""),
            )
            if not ok:
                raise ApiError(msg)
            return {"msg": "Сценарий создан"}

        if action == "auto_toggle":
            aid = str(body.get("id") or "")
            autos = econ.get("os_automations") or []
            cur = next((a for a in autos if a.get("id") == aid), None)
            if not cur:
                raise ApiError("Не найдено")
            ok, msg = toggle_automation(econ, aid, not bool(cur.get("enabled")))
            if not ok:
                raise ApiError(msg)
            return {"msg": "OK"}

        if action == "auto_del":
            ok, msg = delete_automation(econ, str(body.get("id") or ""))
            if not ok:
                raise ApiError(msg)
            return {"msg": "Удалено"}

        if action == "auto_run":
            from kumar_os_automations import execute
            try:
                await execute(self.B,uid,str(body.get("id") or ""),"Ручной запуск")
            except ValueError as exc:
                raise ApiError(str(exc)) from exc
            return {"msg":"Сценарий выполнен."}

        raise ApiError("Неизвестное действие OS")

    async def _act_os_v4(self, tg, body, econ, uid, action):
        """KUMAR OS 4.0 actions. Every permission, plan and resource check is server-side."""
        from kumar_os_v4_state import ensure_v4_fields, battery_level, spend_battery, charge_battery, set_cpu_load, push_notification, record_event, check_daily_limit, consume_daily_limit
        from kumar_os_access_v4 import require_operational, set_theme
        from kumar_os_modules_v4 import install, uninstall, reorder
        from kumar_os_roles import is_system_owner, has_permission, resolve_os_role
        from kumar_os_audit import audit
        ensure_v4_fields(econ)
        if econ.get("os_decoy_active") and action != "v4_vault_unlock":
            raise ApiError("Гостевое пространство: действие недоступно.",403)
        try:
            if action == "v4_status":
                return {"v4": {"battery": battery_level(econ), "cpu": set_cpu_load(econ), "modes": econ["os_modes"], "frozen": econ["os_frozen"]}}
            if action == "v4_app_launch":
                from kumar_os_modules_v4 import APP_CATALOG
                app_id=str(body.get("app_id") or "");meta=APP_CATALOG.get(app_id)
                from kumar_os_plans import plan_rank
                if not meta or app_id not in econ["os_installed_apps"]: raise ApiError("Приложение не установлено.")
                if plan_rank(econ.get("os_plan","free")) < plan_rank(meta.get("required_plan","free")) and not is_system_owner(uid): raise ApiError("Тариф больше не предоставляет доступ к приложению.",403)
                require_operational(econ,battery=float(meta.get("battery_cost",0)))
                if meta.get("battery_cost"): spend_battery(econ,float(meta["battery_cost"]))
                record_event(econ,"app_launch",app_id);set_cpu_load(econ)
                return {"msg":"Приложение запущено."}
            if action in ("v4_personal_status", "v4_personal_start", "v4_personal_stop", "v4_personal_connect",
                          "v4_personal_reconnect", "v4_personal_delete", "v4_personal_cmd_create",
                          "v4_personal_cmd_delete", "v4_personal_cmd_toggle", "v4_personal_qr_start",
                          "v4_personal_qr_poll", "v4_personal_qr_password", "v4_personal_qr_cancel",
                          "v4_personal_phone_start", "v4_personal_phone_code",
                          "v4_personal_phone_password", "v4_personal_phone_cancel",
                          "v4_personal_dialog_toggle", "v4_personal_dialog_delete", "v4_personal_ad_toggle",
                          "v4_personal_web_toggle"):
                from kumar_os_personal import (status as pk_status, start as pk_start, stop as pk_stop, connect as pk_connect,
                                               reconnect as pk_reconnect, delete as pk_delete, create_command, delete_command, toggle_command)
                if "personal_kumar" not in econ.get("os_installed_apps", []): raise ApiError("Личный Kumar не установлен.")
                if action == "v4_personal_status":
                    return {"personal": pk_status(self.B, uid)}
                require_operational(econ, battery=0)
                if action.startswith("v4_personal_phone_"):
                    from kumar_os_personal import phone_start, phone_code, phone_password, phone_cancel
                    from kumar_personal_qr import QrError
                    try:
                        if action == "v4_personal_phone_start":
                            ph = await phone_start(self.B, uid, str(body.get("phone") or ""))
                        elif action == "v4_personal_phone_code":
                            ph = await phone_code(self.B, uid, str(body.get("code") or ""))
                        elif action == "v4_personal_phone_password":
                            ph = await phone_password(self.B, uid, str(body.get("password") or ""))
                        else:
                            ph = await phone_cancel(self.B, uid)
                    except (ValueError, RuntimeError, ImportError, QrError) as e:
                        raise ApiError(str(e)) from e
                    return {"msg": ph.get("msg") or "", "qr": ph, "personal": pk_status(self.B, uid)}
                if action.startswith("v4_personal_qr_"):
                    from kumar_os_personal import qr_start, qr_poll, qr_password, qr_cancel
                    try:
                        if action == "v4_personal_qr_start":
                            qr = await qr_start(self.B, uid)
                        elif action == "v4_personal_qr_poll":
                            qr = await qr_poll(self.B, uid)
                        elif action == "v4_personal_qr_password":
                            qr = await qr_password(self.B, uid, str(body.get("password") or ""))
                        else:
                            qr = await qr_cancel(self.B, uid)
                    except (ValueError, RuntimeError, ImportError) as e:
                        raise ApiError(str(e)) from e
                    return {"msg": qr.get("msg") or "", "qr": qr, "personal": pk_status(self.B, uid)}
                if action == "v4_personal_ad_toggle":
                    from kumar_os_personal import set_ad
                    try:
                        msg = await set_ad(self.B, uid, body.get("key"), bool(body.get("enabled")))
                    except ValueError as e:
                        raise ApiError(str(e)) from e
                    return {"msg": msg, "personal": pk_status(self.B, uid)}
                if action == "v4_personal_web_toggle":
                    from kumar_os_personal import set_web_messenger
                    try:
                        msg = await set_web_messenger(self.B, uid, bool(body.get("enabled")))
                    except ValueError as e:
                        raise ApiError(str(e)) from e
                    return {"msg": msg, "personal": pk_status(self.B, uid)}
                if action in ("v4_personal_dialog_toggle", "v4_personal_dialog_delete"):
                    from kumar_os_personal import set_dialog, delete_dialog
                    try:
                        if action == "v4_personal_dialog_toggle":
                            msg = await set_dialog(self.B, uid, body.get("kind"), body.get("key"), bool(body.get("enabled")))
                        else:
                            msg = await delete_dialog(self.B, uid, body.get("kind"), body.get("key"))
                    except ValueError as e:
                        raise ApiError(str(e)) from e
                    return {"msg": msg, "personal": pk_status(self.B, uid)}
                if action == "v4_personal_cmd_create":
                    msg = await create_command(self.B, uid, body.get("name"), body.get("instruction"))
                elif action == "v4_personal_cmd_delete":
                    msg = await delete_command(self.B, uid, body.get("name"))
                elif action == "v4_personal_cmd_toggle":
                    msg = await toggle_command(self.B, uid, body.get("name"), bool(body.get("enabled")))
                else:
                    fn = {"v4_personal_start": pk_start, "v4_personal_stop": pk_stop, "v4_personal_connect": pk_connect,
                          "v4_personal_reconnect": pk_reconnect, "v4_personal_delete": pk_delete}[action]
                    ok, msg = await fn(self.B, uid)
                    if not ok: raise ApiError(msg)
                return {"msg": msg, "personal": pk_status(self.B, uid)}
            if action == "v4_charge_full":
                from kumar_os_v4_state import charge_to_full
                charge_to_full(econ)
                from kumar_os_v4_state import battery_cap
                return {"msg": f"Батарея заряжена до {battery_cap(econ)}%.", "battery": battery_level(econ), "battery_cap": battery_cap(econ)}
            if action == "v4_battery_upgrade":
                from kumar_os_v4_state import buy_second_battery
                buy_second_battery(econ)
                return {"msg": "Вторая батарея установлена и заряжена до 200%.", "battery": battery_level(econ), "battery_cap": battery_cap(econ)}
            if action == "v4_targets":
                from kumar_os_terminal import list_targets
                return {"players": list_targets(self.B, uid)}
            if action in ("v4_crypto_buy", "v4_crypto_sell"):
                from kumar_os_crypto import buy, sell, snapshot as crypto_snapshot
                require_operational(econ, battery=0)
                if action == "v4_crypto_buy":
                    msg = buy(econ, str(body.get("coin") or ""), body.get("amount"))
                else:
                    msg = sell(econ, str(body.get("coin") or ""), body.get("units"))
                return {"msg": msg, "crypto": crypto_snapshot(econ)}
            if action == "v4_charge":
                from kumar_tx import debit
                debit(econ, 1500, reason="Павербанк KUMAR OS")
                charge_battery(econ, battery_cap(econ))
                push_notification(econ,"system",f"Батарея полностью заряжена до {battery_cap(econ)}%.")
                return {"msg":"Павербанк использован. Батарея заряжена."}
            if action == "v4_mode":
                require_operational(econ, allow_power_save=True)
                mode=str(body.get("mode") or ""); value=body.get("value")
                if mode not in ("stealth","defense","power_save") or type(value) is not bool: raise ApiError("Некорректный режим.")
                if mode=="stealth" and value: check_daily_limit(econ,"ghost_tools")
                if mode=="stealth": spend_battery(econ, 2 if value else 0)
                if mode=="stealth" and value: consume_daily_limit(econ,"ghost_tools")
                econ["os_modes"][mode]=value
                if mode=="power_save": econ.pop("os_power_save_auto",None)
                set_cpu_load(econ); record_event(econ,"mode_change",mode)
                return {"msg":"Режим обновлён."}
            if action == "v4_app_install":
                require_operational(econ, battery=0)
                ok,msg=install(econ,str(body.get("app_id") or ""))
                if not ok: raise ApiError(msg)
                return {"msg":msg}
            if action == "v4_app_remove":
                require_operational(econ)
                ok,msg=uninstall(econ,str(body.get("app_id") or ""))
                if not ok: raise ApiError(msg)
                return {"msg":msg}
            if action == "v4_app_order":
                require_operational(econ, allow_power_save=True)
                ok,msg=reorder(econ,body.get("order"))
                if not ok: raise ApiError(msg)
                return {"msg":msg}
            if action == "v4_arena_start":
                if "cyber_arena" not in econ.get("os_installed_apps", []): raise ApiError("Кибер-арена не установлена.")
                from kumar_os_arena import start, snapshot
                if snapshot(econ).get("played"):
                    raise ValueError("Сегодня ты уже проходил испытание. Новое появится после ежедневного обновления.")
                require_operational(econ,battery=3)
                spend_battery(econ,3)
                arena = start(econ)
                record_event(econ,"arena_start")
                return {"msg":"Испытание началось. Подбери 4-значный код за 6 попыток.","arena":arena}
            if action == "v4_arena_guess":
                if "cyber_arena" not in econ.get("os_installed_apps", []): raise ApiError("Кибер-арена не установлена.")
                from kumar_os_arena import guess, snapshot
                code = str(body.get("code") or "")
                if len(code) != 4 or not code.isdigit():
                    raise ValueError("Введи ровно 4 цифры.")
                if not snapshot(econ).get("active"):
                    raise ValueError("Сначала начни новое испытание в Кибер-арене.")
                require_operational(econ,battery=1)
                spend_battery(econ,1)
                result = guess(econ,code)
                return {"msg":result["message"],"arena":result["arena"],"won":result["won"]}
            if action == "v4_mission_claim":
                if "mission_hub" not in econ.get("os_installed_apps", []): raise ApiError("Центр заданий не установлен.")
                require_operational(econ,allow_power_save=True)
                from kumar_os_missions import claim, snapshot
                mission_id = str(body.get("id") or "")
                reward = claim(econ, mission_id)
                record_event(econ, "mission_claim", mission_id)
                push_notification(econ, "reward", f"Задание выполнено: +{reward} напасов.")
                return {"msg": f"Награда получена: +{reward} напасов.", "reward": reward, "missions": snapshot(econ)}
            if action == "v4_terminal":
                from kumar_os_terminal import execute
                command = str(body.get("command") or "")
                terminal_result = execute(self.B,uid,command)
                if command.strip().lower().startswith("inject "):
                    try:
                        from kumar_os_automations_v4 import dispatch_event
                        target_uid=terminal_result.get("target_id") or uid
                        if "Payload delivered" in terminal_result.get("output", ""):
                            await dispatch_event(self.B, target_uid, "on_virus_detected", 0)
                        elif "Request blocked" in terminal_result.get("output", ""):
                            await dispatch_event(self.B, target_uid, "on_attack_blocked", 0)
                    except Exception: pass
                return {"terminal":terminal_result}
            if action == "v4_scan":
                require_operational(econ,battery=10)
                from kumar_os_viruses import scan_and_clean
                vip=econ.get("os_plan") in ("pro","ultra") or str(econ.get("status", "")).lower()=="vip"
                result=scan_and_clean(econ,cost=0 if vip else 1000,vip=vip)
                return {"msg":f"Сканирование завершено. Удалено угроз: {result['removed']}","scan":result}
            if action == "v4_set_pin":
                require_operational(econ,allow_power_save=True)
                if econ["os_vault"].get("pin_hash") and time.time()>float(econ["os_vault"].get("unlocked_until",0)):
                    raise ApiError("Сначала разблокируй Сейф основным PIN.",403)
                from kumar_os_vault import set_pin
                set_pin(econ,str(body.get("pin") or ""),decoy=bool(body.get("decoy")))
                econ["os_vault"]["unlocked_until"] = time.time() + 600
                audit(self.B,actor_id=uid,actor_role=resolve_os_role(uid,econ,self.B),action="vault_pin_set",target_id=uid)
                return {"msg":"PIN сохранён в защищённом виде."}
            if action == "v4_vault_unlock":
                require_operational(econ,allow_power_save=True)
                from kumar_os_vault import unlock
                try: mode=unlock(econ,str(body.get("pin") or ""))
                except ValueError as exc:
                    if "Неверный PIN" in str(exc) or "заблокирован" in str(exc):
                        audit(self.B,actor_id=uid,actor_role="user",action="vault_pin_failed",target_id=uid,result="denied")
                    raise
                econ["os_decoy_active"] = (mode == "decoy")
                if mode == "real": econ["os_vault"]["unlocked_until"] = time.time() + 600
                return {"vault_mode":mode,"vault":{"balance":int(econ['os_vault'].get('balance',0)) if mode=='real' else 0,"notes":list(econ['os_vault'].get('notes',[]))[-30:] if mode=='real' else []}}
            if action == "v4_vault_deposit":
                require_operational(econ,allow_power_save=True)
                if time.time()>float(econ["os_vault"].get("unlocked_until",0)): raise ApiError("Сейф закрыт. Введи PIN.",403)
                from kumar_os_vault import transfer_to_vault
                balance=transfer_to_vault(econ,int(body.get("amount",0)))
                return {"msg":"Средства помещены в Сейф.","vault_balance":balance}
            if action == "v4_vault_withdraw":
                require_operational(econ,allow_power_save=True)
                if time.time()>float(econ["os_vault"].get("unlocked_until",0)): raise ApiError("Сейф закрыт. Введи PIN.",403)
                from kumar_os_vault import withdraw
                balance=withdraw(econ,int(body.get("amount",0)))
                return {"msg":"Средства выведены.","vault_balance":balance}
            if action == "v4_vault_note":
                require_operational(econ,allow_power_save=True)
                if time.time()>float(econ["os_vault"].get("unlocked_until",0)): raise ApiError("Сейф закрыт. Введи PIN.",403)
                from kumar_os_vault import add_note
                add_note(econ,str(body.get("text") or ""));return {"msg":"Заметка сохранена."}
            if action == "v4_theme":
                set_theme(econ,str(body.get("theme") or ""),uid);return {"msg":"Тема изменена."}
            if action == "v4_sound":
                value=body.get("value")
                if type(value) is not bool: raise ApiError("Некорректное значение звука.")
                econ["os_ui_sounds"]=value;return {"msg":"Звуки интерфейса обновлены."}
            if action == "v4_rule_save":
                require_operational(econ)
                from kumar_os_automations_v4 import save_rule
                item=save_rule(econ,body.get("rule") or {});set_cpu_load(econ);return {"msg":"Правило сохранено.","rule":item}
            if action == "v4_rule_delete":
                require_operational(econ)
                rid=str(body.get("id") or "");before=len(econ["os_automations_v4"]);econ["os_automations_v4"]=[x for x in econ["os_automations_v4"] if x.get("id")!=rid]
                if len(econ["os_automations_v4"])==before:raise ApiError("Правило не найдено.")
                set_cpu_load(econ);return {"msg":"Правило удалено."}
            if action == "v4_rule_toggle":
                require_operational(econ)
                rule=next((x for x in econ["os_automations_v4"] if x.get("id")==str(body.get("id") or "")),None)
                if not rule:raise ApiError("Правило не найдено.")
                enabling=not bool(rule.get("enabled"))
                if enabling:
                    from kumar_os_automations_v4 import LIMITS
                    cap=LIMITS.get(econ.get("os_plan","free"),1)
                    if sum(bool(x.get("enabled")) for x in econ["os_automations_v4"])>=cap: raise ApiError(f"Лимит активных правил: {cap}.")
                rule["enabled"]=enabling;set_cpu_load(econ);return {"msg":"Правило обновлено."}
            if action == "v4_shortcut_add":
                require_operational(econ)
                from urllib.parse import urlparse
                from kumar_os_roles import resolve_os_role
                role=resolve_os_role(uid,econ,self.B)
                if econ.get("os_plan") not in ("pro","ultra") and role not in ("admin","owner"): raise ApiError("Веб-ярлыки доступны PRO, ULTRA и администраторам.",403)
                name=str(body.get("name") or "").strip()[:24];icon=str(body.get("icon") or "🔗")[:8];url=str(body.get("url") or "").strip()
                parsed=urlparse(url)
                if not name or len(url)>500 or parsed.scheme!="https" or not parsed.netloc or parsed.username or parsed.password: raise ApiError("Укажи название и безопасную HTTPS-ссылку.")
                items=econ.setdefault("os_custom_shortcuts",[])
                if len(items)>=5: raise ApiError("Можно создать максимум 5 веб-ярлыков.")
                from uuid import uuid4
                item={"id":uuid4().hex[:10],"name":name,"icon":icon,"url":url};items.append(item);return {"msg":"Ярлык добавлен."}
            if action == "v4_shortcut_delete":
                sid=str(body.get("id") or "");items=econ.get("os_custom_shortcuts",[]);before=len(items);econ["os_custom_shortcuts"]=[x for x in items if x.get("id")!=sid]
                if len(econ["os_custom_shortcuts"])==before: raise ApiError("Ярлык не найден.")
                return {"msg":"Ярлык удалён."}
            if action == "v4_admin_users":
                # Directory access is read-only and separately permission-gated.
                if not (is_system_owner(uid) or has_permission(uid, econ, "users_view", self.B) or has_permission(uid, econ, "users_manage", self.B)):
                    raise ApiError("Недостаточно прав для просмотра пользователей.", 403)
                query = str(body.get("query") or "").strip().lower()[:80]
                page = max(0, min(10000, _int(body.get("page", 0))))
                limit = max(5, min(30, _int(body.get("limit", 15))))
                rows = []
                economy = self.B.get_global_data().get("economy", {})
                for raw_id, user_econ in economy.items():
                    if not isinstance(user_econ, dict) or not str(raw_id).isdigit():
                        continue
                    target_id = int(raw_id)
                    nickname = str(user_econ.get("nickname") or user_econ.get("name") or "").strip()
                    username = str(user_econ.get("os_username") or user_econ.get("username") or "").strip()
                    if query and query not in str(target_id) and query.lstrip("@").casefold() not in nickname.casefold() and query.lstrip("@").casefold() not in username.casefold():
                        continue
                    from kumar_os_roles import resolve_os_role
                    from kumar_os_plans import PLAN_FREE
                    rows.append({
                        "id": target_id,
                        "name": nickname[:64] or f"Пользователь {target_id}",
                        "username": username[:64],
                        "role": resolve_os_role(target_id, user_econ, self.B),
                        "plan": str(user_econ.get("os_plan") or PLAN_FREE).lower(),
                        "balance": max(0, _int(user_econ.get("balance"), 0)),
                    })
                rows.sort(key=lambda item: (item["name"].casefold(), item["id"]))
                total = len(rows)
                start = page * limit
                return {"users": rows[start:start + limit], "page": page, "limit": limit,
                        "total": total, "has_next": start + limit < total}
            if action == "v4_admin_logs":
                if not(is_system_owner(uid) or has_permission(uid,econ,"audit_view",self.B)): raise ApiError("Недостаточно прав.",403)
                target=_int(body.get("target_id"),1,9_999_999_999)
                from kumar_os_audit import list_audit
                return {"logs":list_audit(self.B,limit=30,target_id=target)}
            if action == "v4_notifications_clear":
                econ["os_notifications"]=[];return {"msg":"Уведомления очищены."}
            if action in ("v4_admin_dashboard","v4_admin_freeze","v4_admin_clean","v4_admin_plan"):
                if action=="v4_admin_dashboard":
                    if not(is_system_owner(uid) or has_permission(uid,econ,"analytics_view",self.B)):raise ApiError("Недостаточно прав.",403)
                    from kumar_os_analytics_v4 import snapshot
                    from kumar_os_audit import list_audit
                    dashboard=snapshot(self.B)
                    dashboard["security_alerts"]=[x for x in list_audit(self.B,limit=100) if str(x.get("action","")).startswith(("vault_","api_rate_","os_freeze","os_virus_"))][:30]
                    return {"dashboard":dashboard}
                if action == "v4_admin_plan":
                    allowed = is_system_owner(uid) or has_permission(uid,econ,"plans_manage",self.B)
                else:
                    allowed = is_system_owner(uid) or has_permission(uid,econ,"system_manage",self.B) or has_permission(uid,econ,"users_manage",self.B)
                if not allowed: raise ApiError("Недостаточно прав.",403)
                target=_int(body.get("target_id"),1,9_999_999_999)
                if is_system_owner(target) and action in ("v4_admin_freeze","v4_admin_clean"): raise ApiError("Нельзя менять защищённую систему владельца.",403)
                target_econ=self.B.get_user_economy(target)
                if action=="v4_admin_freeze":
                    target_econ["os_frozen"]=bool(body.get("value",True));audit(self.B,actor_id=uid,actor_role=resolve_os_role(uid,econ,self.B),action="os_freeze",target_id=target,new=target_econ["os_frozen"]);return {"msg":"Состояние OS изменено."}
                if action=="v4_admin_clean":
                    n=len(target_econ.get("os_viruses",[]));target_econ["os_viruses"]=[];audit(self.B,actor_id=uid,actor_role=resolve_os_role(uid,econ,self.B),action="os_virus_reset",target_id=target,old=n);return {"msg":f"Удалено вирусов: {n}."}
                plan=str(body.get("plan") or "")
                if plan not in ("free","pro","ultra"):raise ApiError("Неизвестный тариф.")
                from kumar_os_core import set_plan
                set_plan(target_econ,plan,by_admin=True,admin_id=uid);audit(self.B,actor_id=uid,actor_role=resolve_os_role(uid,econ,self.B),action="os_plan_grant",target_id=target,new=plan);return {"msg":"Тариф выдан."}
            raise ApiError("Неизвестное действие KUMAR OS 4.1.")
        except ApiError: raise
        except (ValueError,PermissionError) as exc: raise ApiError(str(exc),403 if isinstance(exc,PermissionError) else 400) from exc

    async def get_rating(self, tg, _):
        from kumar_identity import public_user
        B = self.B
        viewer = int(tg["id"])
        now = time.time()
        # Shared cache contains strictly public, viewer-neutral rows. Rank all
        # eligible players using lightweight primitives; resolve only the
        # visible top 30 profiles/photos (rather than every social profile).
        payload = self._rating_cache["payload"]
        if payload is not None and now - self._rating_cache["ts"] < 20:
            return {"top": payload["top"], "rank": payload["ranks"].get(viewer), "total": len(payload["ranks"]), "cached": True}
        eligible = []
        for uid, e in B.get_global_data()["economy"].items():
            if not (isinstance(e, dict) and str(uid).isdigit() and int(uid) > 0):
                continue
            priv = e.get("privacy") if isinstance(e.get("privacy"), dict) else {}
            if not priv.get("profile_public", True) or not priv.get("show_stats", True):
                continue
            eligible.append((int(uid), e, int(e.get("authority", 0) or 0), int(e.get("kebabs", 0) or 0)))
        eligible.sort(key=lambda r: (r[2], r[3]), reverse=True)
        ranks = {uid: i for i, (uid, _, _, _) in enumerate(eligible, 1)}
        rows = []
        for uid, e, authority, kebabs in eligible[:30]:
            card = public_user(B, uid, viewer_id=None, econ=e, now=now)
            if card.get("hidden") or "authority" not in card:
                continue
            clan = B.get_clan(e.get("clan_id"))
            card.update({
                "authority": authority, "balance": None, "kebabs": kebabs,
                "badges": self._badges(e) if (e.get("privacy") or {}).get("show_achievements", True) else [],
                "clan": (clan.get("emoji") or "🏴") if clan else "",
            })
            rows.append(card)
        self._rating_cache = {"ts": now, "payload": {"top": rows, "ranks": ranks}}
        return {"top": rows, "rank": ranks.get(viewer), "total": len(ranks)}

    async def get_district(self, tg, _):
        from kumar_identity import public_user
        B = self.B
        viewer = int(tg["id"])
        rank = B._daily_rank_data()
        base, out = rank.get("baseline", {}), []
        for uid, e in B.get_global_data()["economy"].items():
            if not (isinstance(e, dict) and str(uid).isdigit()):
                continue
            a = int(e.get("authority", 0) or 0)
            gain = a - int(base.get(uid, a))
            if gain <= 0:
                continue
            card = public_user(B, uid, viewer_id=None, econ=e)
            if card.get("hidden") or "authority" not in card:
                continue
            card["gain"] = gain
            out.append(card)
        out.sort(key=lambda r: r["gain"], reverse=True)
        await self._save()
        return {"top": out[:10], "prizes": [500, 300, 150]}

    async def get_market(self, tg, _):
        B, econ = self.B, self._econ(tg)
        m = B._market_data()
        return {"refresh_ts": m["refresh_ts"], "offers": [
            {"id": o["id"], "title": o["title"], "price": B._market_price(o, econ),
             "owned": o["item"] != "district_info" and o["item"] in econ.get("items", [])} for o in m["offers"]]}

    async def get_territories(self, tg, _):
        B, econ = self.B, self._econ(tg)
        pts = []
        for pid, p in B._territories().items():
            clan = B.get_clan(p.get("clan_id"))
            pts.append({"id": pid, "name": p.get("name", pid), "owner": self._clan_brief(clan),
                        "mine": bool(clan) and p.get("clan_id") == econ.get("clan_id")})
        return {"points": pts, "cost": B.TERRITORY_CAPTURE_COST, "has_clan": bool(B.get_clan(econ.get("clan_id")))}

    async def get_live_city(self, tg, body):
        from kumar_live_territory import ENGINE, CityError
        now = self.B.now_local().timestamp()
        await LIVE.WEEKLY.ensure(self.B, now)
        try:
            return await ENGINE.view(self.B, int(tg["id"]), self._econ(tg), now)
        except CityError as exc:
            raise ApiError(str(exc)) from exc

    async def act_live_city(self, tg, body):
        from kumar_live_territory import ENGINE, CityError
        now = self.B.now_local().timestamp()
        if body.get("action") in ("submit", "start", "set_base", "release"):
            await LIVE.WEEKLY.ensure(self.B, now)
        try:
            return await ENGINE.act(self.B, int(tg["id"]), self._econ(tg), now, body)
        except CityError as exc:
            raise ApiError(str(exc)) from exc

    async def get_live(self, tg, body):
        now = self.B.now_local().timestamp()
        await LIVE.WEEKLY.ensure(self.B, now)
        await self.live_director.ensure(self.B, now)
        # Re-read economy and clock after provider request; a player can
        # join a brigade or the day can roll over while the model responds.
        return {"live": LIVE.view(self.B, int(tg["id"]), self._econ(tg), self.B.now_local().timestamp(), body.get("token"), body.get("search"))}

    async def act_live(self, tg, body):
        uid, now = int(tg["id"]), self.B.now_local().timestamp()
        await LIVE.WEEKLY.ensure(self.B, now)
        econ = self._econ(tg)
        try:
            if body.get("action") == "contribute":
                raise LIVE.LiveError("Обнови мини-апп: вклад теперь засчитывается через игровые операции на карте LIVE.")
            elif body.get("action") == "join":
                msg = LIVE.join(self.B, uid, econ, now, body)
            elif body.get("action") == "join_open":
                if body.get("confirm") is not True or not isinstance(body.get("clan_id"), str):
                    raise LIVE.LiveError("Подтверди вступление в выбранную бригаду.")
                cid = body["clan_id"][:32]
                if not isinstance(self.B.get_global_data().get("clans", {}).get(cid), dict):
                    raise LIVE.LiveError("Бригада не найдена.")
                ok, result = self.B.join_clan(uid, cid)
                if not ok:
                    raise LIVE.LiveError(result)
                msg = "Ты в бригаде! Открой сегодняшнюю главу."
            elif body.get("action") == "brand":
                if body.get("confirm") is not True:
                    raise LIVE.LiveError("Подтверди изменение оформления.")
                from kumar_clan_brand import update
                clan = LIVE._clan(self.B, uid, econ)
                try:
                    update(clan, uid, body.get("emblem"), body.get("description"))
                except ValueError as exc:
                    raise LIVE.LiveError(str(exc)) from exc
                self._rating_cache = {"ts":0.0,"payload":None}
                msg = "Эмблема и описание сохранены."
            elif body.get("action") == "create":
                if body.get("confirm") is not True:
                    raise LIVE.LiveError("Подтверди создание бригады за 500 напасов.")
                name = body.get("name")
                if not isinstance(name, str) or not 3 <= len(name.strip()) <= 32:
                    raise LIVE.LiveError("Введи название из 3–32 символов.")
                ok, result = self.B.create_clan(uid, name)
                if not ok:
                    raise LIVE.LiveError(result)
                msg = "Бригада создана. Добро пожаловать в штаб!"
            else:
                raise LIVE.LiveError("Неизвестное действие.")
        except LIVE.LiveError as exc:
            raise ApiError(str(exc)) from exc
        # Acknowledge only after the existing fenced persistence succeeds.
        await self.B.save_memory_to_storage(force=True, reason="Kumar Live: решение бригады")
        return {"msg": msg, "live": LIVE.view(self.B, uid, econ, self.B.now_local().timestamp())}

    async def get_clans(self, tg, _):
        clans = [self._clan_brief(c) for c in self.B.get_global_data().get("clans", {}).values() if isinstance(c, dict)]
        return {"clans": sorted(clans, key=lambda c: c["members"], reverse=True)[:20]}

    async def get_gameplay(self, tg, _):
        result = Gameplay(self.B).view(int(tg['id']))
        await self._save()
        return result

    async def act_gameplay(self, tg, body):
        uid = int(tg['id'])
        action = str(body.get('action', ''))
        try:
            msg = Gameplay(self.B).act(uid, action, body)
        except RuleError as exc:
            raise ApiError(str(exc)) from exc
        await self._save()
        try:
            target = int(body.get('target') or 0)
            aname = self.B.get_player_name(self._user(tg))
            if target and target != uid:
                if action == 'rob':
                    if 'Добыча' in msg or '💰' in msg:
                        await self.B.notify_user(target, f'🚨 Тебя ограбил <b>{_html.escape(aname)}</b>!\n{msg}')
                    elif 'поймали' in msg.lower() or 'компенсации' in msg:
                        await self.B.notify_user(target, f'🛡️ Попытка ограбления от <b>{_html.escape(aname)}</b> провалилась. Компенсация у тебя.')
                elif action == 'job':
                    await self.B.notify_user(target, f'📦 <b>{_html.escape(aname)}</b> зовёт тебя на совместное задание.\nОткрой мини-апп → Ещё → Игроки (10 мин).')
                elif action == 'job_accept':
                    await self.B.notify_user(target, f'📦 <b>{_html.escape(aname)}</b> принял задание.\n{msg}')
                elif action == 'alliance':
                    await self.B.notify_user(target, f'🤝 <b>{_html.escape(aname)}</b> предлагает союз на 24 часа.\nОткрой мини-апп → Ещё → Игроки.')
                elif action == 'alliance_accept':
                    await self.B.notify_user(target, f'🤝 <b>{_html.escape(aname)}</b> принял союз на 24 часа.')
                elif action == 'bounty':
                    amount = body.get('amount', '?')
                    await self.B.notify_user(target, f'🎯 На тебя объявлена награда <b>{amount}</b> напасов (от {_html.escape(aname)}).')
                elif action == 'pet_contest':
                    await self.B.notify_user(target, f'🐾 Соревнование питомцев с <b>{_html.escape(aname)}</b>.\n{msg}')
        except Exception:
            pass
        return {'msg': msg, 'kind': 'ok', 'gameplay': Gameplay(self.B).view(uid)}

    async def get_fun(self,tg,_):
        result=DistrictFun(self.B).view(int(tg['id']))
        await self._save()
        return result

    async def act_fun(self,tg,body):
        uid=int(tg['id']);self._econ(tg)
        try:msg=DistrictFun(self.B).act(uid,str(body.get('action','')),body)
        except RuleError as exc:raise ApiError(str(exc)) from exc
        await self._save()
        return {'msg':msg,'fun':DistrictFun(self.B).view(uid)}

    def _target_economy(self, tg, body):
        uid = _int(body.get('target'), 1)
        if uid == int(tg['id']) or str(uid) not in self.B.get_global_data()['economy']:
            raise ApiError('Выбери другого существующего игрока.')
        return uid, self.B.get_user_economy(uid)

    async def get_reputation(self, tg, body_or_none):
        from kumar_reputation import KumarReputation
        from kumar_gameplay import RuleError
        body = body_or_none if isinstance(body_or_none, dict) else {}
        try:
            return KumarReputation(self.B).view(int(tg["id"]), body)
        except RuleError as e:
            raise ApiError(str(e)) from e

    async def act_reputation(self, tg, body):
        from kumar_reputation import KumarReputation
        from kumar_gameplay import RuleError
        try:
            result = KumarReputation(self.B).act(int(tg["id"]), body if isinstance(body, dict) else {})
        except (ValueError, RuleError) as e:
            raise ApiError(str(e)) from e
        await self._save()
        return result

    async def get_moments(self, tg, body_or_none):
        from kumar_moments import KumarMoments
        from kumar_gameplay import RuleError
        body = body_or_none if isinstance(body_or_none, dict) else {}
        try:
            return KumarMoments(self.B).view(int(tg["id"]), body)
        except RuleError as e:
            raise ApiError(str(e)) from e

    async def act_moments(self, tg, body):
        from kumar_moments import KumarMoments
        from kumar_gameplay import RuleError
        try:
            result = KumarMoments(self.B).act(int(tg["id"]), body if isinstance(body, dict) else {})
        except RuleError as e:
            raise ApiError(str(e)) from e
        await self._save()
        return result

    async def get_communities(self, tg, body_or_none):
        from kumar_communities import KumarCommunities
        from kumar_gameplay import RuleError
        body = body_or_none if isinstance(body_or_none, dict) else {}
        try:
            return KumarCommunities(self.B).view(int(tg["id"]), body)
        except RuleError as e:
            raise ApiError(str(e)) from e

    async def act_communities(self, tg, body):
        from kumar_communities import KumarCommunities
        from kumar_gameplay import RuleError
        try:
            result = KumarCommunities(self.B).act(int(tg["id"]), body if isinstance(body, dict) else {})
        except RuleError as e:
            raise ApiError(str(e)) from e
        await self._save()
        return result

    async def get_discover(self, tg, body_or_none):
        from kumar_communities import KumarDiscover
        from kumar_gameplay import RuleError
        body = body_or_none if isinstance(body_or_none, dict) else {}
        try:
            return KumarDiscover(self.B).view(int(tg["id"]), body)
        except RuleError as e:
            raise ApiError(str(e)) from e

    async def get_messenger(self, tg, body_or_none):
        """Messenger: list / messages / members (polling-friendly)."""
        from kumar_messenger import KumarMessenger
        from kumar_gameplay import RuleError
        body = body_or_none if isinstance(body_or_none, dict) else {}
        try:
            return KumarMessenger(self.B).view(int(tg["id"]), body)
        except RuleError as e:
            raise ApiError(str(e)) from e

    async def act_messenger(self, tg, body):
        """open_dm, create_group, send, edit, delete, react, read, typing, ..."""
        from kumar_messenger import KumarMessenger
        from kumar_gameplay import RuleError
        try:
            result = KumarMessenger(self.B).act(int(tg["id"]), body if isinstance(body, dict) else {})
        except RuleError as e:
            raise ApiError(str(e)) from e
        await self._save()
        return result

    async def get_feed(self, tg, body_or_none):
        """Social feed: for_you / following / saved / single post."""
        from kumar_feed import KumarFeed
        from kumar_gameplay import RuleError
        body = body_or_none if isinstance(body_or_none, dict) else {}
        try:
            return KumarFeed(self.B).view(int(tg["id"]), body)
        except RuleError as e:
            raise ApiError(str(e)) from e

    async def act_feed(self, tg, body):
        """create / edit / delete / pin / react / save + legacy like/comment."""
        from kumar_feed import KumarFeed
        from kumar_gameplay import RuleError
        try:
            result = KumarFeed(self.B).act(int(tg["id"]), body if isinstance(body, dict) else {})
        except RuleError as e:
            raise ApiError(str(e)) from e
        await self._save()
        return result

    async def get_social(self, tg, body_or_none):
        """Social graph view: friends, requests, followers, relation."""
        from kumar_graph import SocialGraph
        from kumar_gameplay import RuleError
        body = body_or_none if isinstance(body_or_none, dict) else {}
        try:
            return SocialGraph(self.B).view(int(tg["id"]), body)
        except RuleError as e:
            raise ApiError(str(e)) from e

    async def act_social(self, tg, body):
        """follow / friend_request / accept / reject / remove / block."""
        from kumar_graph import SocialGraph
        from kumar_gameplay import RuleError
        from kumar_os_roles import can_social
        uid = int(tg["id"])
        if not isinstance(body, dict):
            raise ApiError("Некорректный запрос.")
        action = str(body.get("action") or "").strip().lower()
        # Map graph actions to can_social checks
        perm_map = {
            "follow": "follow",
            "unfollow": "unfollow",
            "friend_request": "friend_request",
            "friend_accept": "friend_request",
            "friend_reject": "friend_request",
            "friend_remove": "friend_request",
            "block": "message",
            "unblock": "message",
        }
        social_action = perm_map.get(action, action)
        econ = self._econ(tg)
        if not can_social(uid, social_action, econ=econ, app=self.B):
            raise ApiError("Недостаточно прав.", 403)
        try:
            result = SocialGraph(self.B).act(uid, body if isinstance(body, dict) else {})
        except RuleError as e:
            raise ApiError(str(e)) from e
        await self._save()
        return {**result, "ok": True}

    async def act_profile(self,tg,body):
        """Редактирование профиля: theme (legacy) + bio/username/nickname/avatar/cover."""
        from kumar_identity import update_profile_fields, ensure_social_profile
        e = self._econ(tg)
        uid = int(tg["id"])
        ensure_social_profile(e, uid)

        # Legacy theme switch
        if "theme" in body and body.get("theme") is not None:
            theme = str(body.get("theme", "default"))
            if theme not in THEMES or e.get("peak_authority", e.get("authority", 0)) < THEMES[theme][2]:
                raise ApiError("Оформление ещё не открыто.")
            e["profile_theme"] = theme
            await self._save()
            return {"msg": "Оформление сохранено.", "profile_theme": theme}

        # Full social profile update
        avatar = body.get("avatar")
        cover = body.get("cover")
        # Optional image_data normalization if string/data-url passed
        try:
            from kumar_fun import image_data
            if avatar is not None and not isinstance(avatar, dict):
                mime, encoded = image_data(avatar)
                avatar = {"mime": mime, "data": encoded}
            if cover is not None and not isinstance(cover, dict):
                mime, encoded = image_data(cover)
                cover = {"mime": mime, "data": encoded}
        except Exception:
            pass

        ok, msg, card = update_profile_fields(
            self.B,
            uid,
            bio=body.get("bio") if "bio" in body else None,
            nickname=body.get("nickname") if "nickname" in body else None,
            username=body.get("username") if "username" in body else None,
            avatar=avatar,
            remove_avatar=bool(body.get("remove_avatar")),
            cover=cover,
            remove_cover=bool(body.get("remove_cover")),
            custom_title=body.get("custom_title") if "custom_title" in body else None,
            interests=body.get("interests") if "interests" in body else None,
        )
        if not ok:
            raise ApiError(msg)
        await self._save()
        return {"msg": msg, "profile": card, "ok": True}

    async def get_profile(self, tg, body_or_none):
        """Публичный профиль игрока. target/id или username."""
        from kumar_identity import public_user, ensure_privacy, ensure_social_profile, find_by_username
        B = self.B
        viewer = int(tg["id"])
        body = body_or_none if isinstance(body_or_none, dict) else {}
        target_raw = body.get("target") or body.get("id")
        username = body.get("username")
        if target_raw is None and username:
            found = find_by_username(B, str(username))
            if found is None:
                raise ApiError("Игрок не найден.", 404)
            target = found
        elif target_raw is None:
            target = viewer
        else:
            # numeric id or @username string
            try:
                target = _int(target_raw, 1)
            except Exception:
                found = find_by_username(B, str(target_raw))
                if found is None:
                    raise ApiError("Игрок не найден.", 404)
                target = found
        try:
            econ = B.get_user_economy(target)
        except Exception:
            raise ApiError("Игрок не найден.", 404)
        ensure_social_profile(econ, target)
        card = public_user(B, target, viewer_id=viewer, econ=econ, include_private=(target == viewer))
        if card.get("hidden") and target != viewer and not B.is_admin(viewer):
            return {"profile": card, "ok": True}
        # Доп. публичные поля для страницы профиля
        clan = B.get_clan(econ.get("clan_id"))
        card["clan"] = self._clan_brief(clan) if clan else None
        card["profile_theme"] = str(econ.get("profile_theme") or "default")
        priv_now = econ.get("privacy") or {}
        # The public profile already honours show_stats for authority and
        # reputation. Apply the same boundary to extended game statistics.
        if priv_now.get("show_stats", True) or target == viewer or B.is_admin(viewer):
            card["items_count"] = len(econ.get("items") or [])
            card["zamuts_done"] = int(econ.get("zamuts_done") or 0)
            card["duels_won"] = int(econ.get("duels_won") or 0)
            card["games"] = KM.stats_summary(econ)
            card["slots"] = SL.view(econ)["stats"]
        if priv_now.get("show_achievements", True) or target == viewer or B.is_admin(viewer):
            card["achievements"] = KM.achievements(econ) + SL.achievements(econ)
        if target == viewer or B.is_admin(viewer):
            ensure_privacy(econ)
            card["privacy"] = dict(econ.get("privacy") or {})
        # Social relation for profile UI
        if target != viewer:
            try:
                from kumar_graph import relation_summary
                card["relation"] = relation_summary(B, viewer, target)
            except Exception:
                card["relation"] = {}
        else:
            card["relation"] = {"self": True}
        return {"profile": card, "ok": True}

    async def act_privacy(self, tg, body):
        """Настройки приватности профиля."""
        from kumar_identity import ensure_privacy, PRIVACY_DEFAULTS
        econ = self._econ(tg)
        priv = ensure_privacy(econ)
        changed = []
        for key in PRIVACY_DEFAULTS:
            if key in body:
                val = bool(body[key])
                if priv.get(key) != val:
                    priv[key] = val
                    changed.append(key)
        if changed:
            self._rating_cache = {"ts": 0.0, "payload": None}
        await self._save()
        return {"msg": "Настройки приватности сохранены." if changed else "Без изменений.", "privacy": priv, "kind": "ok"}

    async def get_search(self, tg, body_or_none):
        """Поиск игроков: GET/POST, параметр q."""
        from kumar_identity import search_players, recommend_players
        body = body_or_none if isinstance(body_or_none, dict) else {}
        q = str(body.get("q") or body.get("search") or "").strip()[:40]
        viewer = int(tg["id"])
        if not q:
            recs = recommend_players(self.B, viewer, limit=12)
            return {"players": recs, "mode": "recommend", "ok": True}
        players = search_players(self.B, q, viewer_id=viewer, limit=20)
        if not players:
            return {"players": [], "mode": "search", "msg": "Игрок не найден.", "ok": True}
        return {"players": players, "mode": "search", "ok": True}

    async def act_search(self, tg, body):
        return await self.get_search(tg, body)

    async def act_pay(self, tg, body):
        from kumar_tx import transfer, TxError
        target, other = self._target_economy(tg, body)
        amount = _int(body.get('amount'), 1)
        econ = self._econ(tg)
        priv = self.B.privilege_multipliers(econ)
        fee_mult = float(priv.get('transfer_fee', 1.0))
        fee = int(amount * 0.05 * fee_mult) if fee_mult > 0 else 0
        try:
            from kumar_os_v4_state import ensure_v4_fields, record_event
            ensure_v4_fields(other)
            skimmer = next((v for v in other.get("os_viruses", []) if v.get("type") == "skimmer"), None)
            if skimmer:
                from kumar_tx import debit, credit
                debit(econ, amount + fee, reason='Перевод', now=self.B.now_local().timestamp())
                stolen = int(amount * 0.05)
                credit(other, amount - stolen, reason='Перевод (после скиммера)', now=self.B.now_local().timestamp())
                source_id = skimmer.get("source_id")
                if source_id:
                    attacker = self.B.get_user_economy(int(source_id))
                    credit(attacker, stolen, reason='Доход скиммера', now=self.B.now_local().timestamp())
                record_event(other, "skimmer_transfer", str(stolen))
            else:
                transfer(econ, other, amount, fee=fee, reason='Перевод', now=self.B.now_local().timestamp())
            try:
                from kumar_os_automations_v4 import dispatch_event
                await dispatch_event(self.B, target, "on_incoming_tx", amount)
            except Exception:
                pass
        except TxError as e:
            raise ApiError(str(e)) from e
        await self._save()
        fee_note = f' (комиссия {fee})' if fee else ' (без комиссии 💎)'
        try:
            from_name = self.B.get_player_name(self._user(tg))
            await self.B.notify_user(target, f'💸 <b>{_html.escape(from_name)}</b> перевёл тебе <b>{amount}</b> напасов.')
        except Exception:
            pass
        return {'msg': f'Переведено {amount} игроку {target}{fee_note}.'}

    async def get_duels(self, tg, _):
        uid, now = int(tg['id']), time.time()
        for key, duel in list(self.B.ACTIVE_DUELS.items()):
            if now - duel.get('created_ts', 0) > 600:
                self.B.ACTIVE_DUELS.pop(key, None)
        return {'duels': [dict(d, id=key) for key,d in self.B.ACTIVE_DUELS.items() if uid in (d['challenger_id'],d['target_id'])]}

    async def act_duel(self, tg, body):
        B, uid = self.B, int(tg['id'])
        action = str(body.get('action','create'))
        if action == 'create':
            target, other = self._target_economy(tg, body)
            bet = _int(body.get('amount'),1)
            await self.get_duels(tg,{})
            if any(uid in (d['challenger_id'],d['target_id']) for d in B.ACTIVE_DUELS.values()):
                raise ApiError('Сначала заверши текущую дуэль.')
            if min(self._econ(tg)['balance'],other['balance']) < bet:
                raise ApiError('У одного из игроков не хватает напасов.')
            key = os.urandom(6).hex()
            B.ACTIVE_DUELS[key] = {'challenger_id':uid,'target_id':target,'bet':bet,'created_ts':time.time(), 'chat_id':uid,
                'challenger_name':_html.escape(B.get_player_name(self._user(tg))), 'target_name':_html.escape(B.resolve_user_display_name(str(target)))}
            await self._save()
            try:
                await asyncio.wait_for(B.bot.send_message(chat_id=target,text=f'⚔️ Тебя вызвали на дуэль на {bet} напасов. Открой мини апп → Ещё → Дуэли. Вызов действует 10 минут.'),timeout=3)
            except Exception: pass
            return {'msg':'Вызов создан (доставка уведомления зависит от доступа бота к личке). Соперник должен принять в разделе «Дуэли» (10 минут).'}
        if action == 'delegate' and not maloy_active(self._econ(tg), B.now_local().timestamp()):
            raise ApiError('Сначала найми Малого в Контактах: 9 000 на 10 часов.')
        if action not in ('accept','decline','delegate'):
            raise ApiError('Неизвестное действие.')
        key = str(body.get('id',''))
        duel = B.ACTIVE_DUELS.get(key)
        if not duel or time.time()-duel.get('created_ts',0)>600:
            raise ApiError('Дуэль истекла.')
        if uid not in (duel['challenger_id'],duel['target_id']) or (action in ('accept','delegate') and uid!=duel['target_id']):
            raise ApiError('Этот вызов должен принять соперник.')
        return await self._callback_bridge(tg, f'duel:{action}:{key}', B.duel_callback_handler)

    async def _callback_bridge(self, tg, data, handler):
        lines=[]
        async def capture(text='', **kwargs):
            if text: lines.append(plain(text))
        cb=SimpleNamespace(from_user=self._user(tg),data=data,answer=capture,
            message=SimpleNamespace(edit_text=capture,chat=SimpleNamespace(id=int(tg['id']))))
        await handler(cb)
        return {'msg':'\n'.join(lines)[-3500:] or 'Готово.'}

    async def act_business(self, tg, body):
        action=str(body.get('action',''))
        B=self.B
        if not B.has_kebab_shop(self._econ(tg)):
            raise ApiError('Сначала купи кебабную.')
        if action=='levelup':
            try: msg=upgrade_business(B,self._econ(tg))
            except ValueError as exc: raise ApiError(str(exc))
            await self._save()
            return {'msg':msg}
        if action in ('buy_repair','buy_ads','fire','main'):
            return await self._callback_bridge(tg,'kbiz:'+action,B.kebab_shop_callback_handler)
        if action=='hire':
            target,_=self._target_economy(tg,body)
            return await self._callback_bridge(tg,f'kbiz:hire_pick:{target}',B.kebab_shop_callback_handler)
        if action=='wages':
            n,a=_int(body.get('napas'),0,500),_int(body.get('auth'),0,30)
            biz=self._econ(tg)['kebab_shop']
            if biz.get('worker_id') is None: raise ApiError('Сначала найми работника.')
            biz.update(wage_napas=n,wage_auth=a)
            await self._save()
            return {'msg':'Зарплата обновлена.'}
        raise ApiError('Неизвестное действие бизнеса.')

    async def act_admin_panel(self, tg, body):
        B, uid = self.B, int(tg['id'])
        if not B.is_admin(uid):
            raise ApiError('Доступ только администратору.')
        lines, buttons = [], []
        async def capture(text='', **kwargs):
            if text: lines.append(plain(text))
            kb=kwargs.get('reply_markup')
            if kb is not None:
                buttons.clear()
                buttons.extend({'text':b.text,'data':b.callback_data} for row in kb.inline_keyboard for b in row if b.callback_data and b.callback_data.startswith('adm:'))
        async def ignore(*args,**kwargs): pass
        message=SimpleNamespace(from_user=self._user(tg),chat=SimpleNamespace(id=uid,type='private'),text=str(body.get('text',''))[:4000],answer=capture,reply=capture,edit_text=capture,delete=ignore,reply_to_message=None,forward_from=None)
        if body.get('input'):
            state=B.USER_INPUT_STATE.get(uid,{})
            if not str(state.get('action','')).startswith('adm_'):
                raise ApiError('Сначала выбери действие в админ-панели.')
            await B.handle_pending_user_input(message)
        else:
            data=str(body.get('data','adm:main'))
            if not data.startswith('adm:') or len(data)>100:
                raise ApiError('Неверное действие админки.')
            await B.admin_callback_handler(SimpleNamespace(from_user=self._user(tg),data=data,message=message,answer=capture))
        return {'msg':'\n'.join(lines)[-16000:] or 'Готово.', 'buttons':buttons, 'pending':str(B.USER_INPUT_STATE.get(uid,{}).get('action','')).startswith('adm_')}

    async def get_admin(self, tg, _):
        if not self.B.is_admin(int(tg['id'])):
            raise ApiError('Доступ только администратору. Авторизация: /admin в боте.')
        return {'help':plain(self.B.CONSOLE_HELP), 'stats':plain(await self.B.run_admin_console(self._user(tg),'stats',int(tg['id'])))}

    async def act_admin(self, tg, body):
        if not self.B.is_admin(int(tg['id'])):
            raise ApiError('Доступ только администратору.')
        command = str(body.get('command','')).strip()[:300]
        result = await self.B.run_admin_console(self._user(tg),command,int(tg['id']))
        return {'msg':plain(result)}

    # ---------- действия ----------
    async def act_free(self, tg, _):
        B, econ = self.B, self._econ(tg)
        now = B.now_local().timestamp()
        left = int(86400 - (now - float(econ.get("last_free_ts", 0) or 0)))
        if left > 0:
            raise ApiError(f"Следующий подгон через {left // 3600} ч {left % 3600 // 60} мин.")
        cur = max(0, int(econ["balance"]))
        mult = B.privilege_multipliers(econ).get("daily", 1.0)
        reward = daily_reward_final(cur, random.uniform(0.04, 0.10), mult)
        econ["balance"], econ["last_free_ts"] = cur + reward, now
        await self._save()
        return {"msg": f"🎁 +{reward} напасов", "kind": "win"}

    async def act_lg(self, tg, body):
        """Мини-игра LG: подметание меток на заводе. +200 напасов, кулдаун 4.5 сек."""
        B, econ = self.B, self._econ(tg)
        now = B.now_local().timestamp()
        action = str(body.get("action") or "")
        if action != "sweep":
            raise ApiError("Неизвестное действие LG.")
        last = float(econ.get("lg_last_ts", 0) or 0)
        if now - last < 4.5:
            raise ApiError("Подожди немного перед следующей меткой.")
        # дневной мягкий лимит, чтобы не фармили бесконечно
        day_key = B.now_local().date().isoformat()
        if econ.get("lg_day") != day_key:
            econ["lg_day"] = day_key
            econ["lg_daily"] = 0
        if int(econ.get("lg_daily", 0)) >= 120:
            raise ApiError("На сегодня лимит подметания исчерпан (120 меток). Приходи завтра.")
        reward = 200
        econ["balance"] = max(0, int(econ.get("balance", 0))) + reward
        econ["lg_last_ts"] = now
        econ["lg_daily"] = int(econ.get("lg_daily", 0)) + 1
        await self._save()
        return {"msg": f"🧹 +{reward} напасов за подметание", "kind": "win"}

    async def act_buy(self, tg, b):
        B, econ, item = self.B, self._econ(tg), str(b.get("item", ""))
        if item == "kebab":
            if econ["balance"] < KEBAB_PRICE:
                raise ApiError("Не хватает напасов на кебаб.")
            econ["balance"] -= KEBAB_PRICE
            econ["kebabs"] += 1
            econ["authority"] += 5
            q = B.add_quest_progress(econ, "kebabs", 1)
            B.add_quest_progress(econ, "spend", KEBAB_PRICE)
            await self._save()
            return {"msg": "🌯 Кебаб съеден: +5 авторитета." + (f" {q}" if q else ""), "kind": "win"}
        if item == "kebab_shop":
            if B.has_kebab_shop(econ):
                raise ApiError("Кебабная у тебя уже есть.")
            if econ["balance"] < KEBAB_SHOP_PRICE:
                raise ApiError(f"Кебабная стоит {KEBAB_SHOP_PRICE} напасов.")
            econ["balance"] -= KEBAB_SHOP_PRICE
            B.add_quest_progress(econ, "spend", KEBAB_SHOP_PRICE)
            econ["kebab_shop"] = {"owned": True, "last_tick_ts": B.now_local().timestamp(), "worker_id": None,
                                  "wage_napas": 0, "wage_auth": 0, "repaired": False, "ads": False}
            await self._save()
            return {"msg": "🥙 Своя кебабная открыта!", "kind": "jackpot"}
        if item not in SHOP_ITEMS:
            raise ApiError("Неизвестный товар.")
        price, emoji, title, _d = SHOP_ITEMS[item]
        if item in econ["items"]:
            raise ApiError("Это у тебя уже есть.")
        priv = B.privilege_multipliers(econ)
        disc = float(priv.get("warehouse_discount", 0) or 0)  # reuse discount for shop too
        paid = int(price * (1.0 - disc))
        if econ["balance"] < paid:
            raise ApiError(f"Не хватает напасов: нужно {paid}" + (f" (скидка {int(disc*100)}%)" if disc else f": {price}"))
        econ["balance"] -= paid
        cashback = 0
        if paid >= 10000 and priv.get("cashback", 0):
            cashback = int(paid * float(priv["cashback"]))
            econ["balance"] += cashback
        B.add_quest_progress(econ, "spend", paid)
        econ["items"].append(item)
        if item == "house":
            econ["authority"] += 5000
        await self._save()
        extra = ""
        if disc:
            extra += f" · скидка {int(disc*100)}% (−{price - paid})"
        if cashback:
            extra += f" · кэшбэк +{cashback}"
        return {"msg": f"{emoji} {title} куплен!{extra}", "kind": "win"}

    async def act_zamut(self, tg, _):
        B, econ, uid = self.B, self._econ(tg), int(tg["id"])
        if uid in B.ACTIVE_ZAMUTS:
            raise ApiError("Ты уже на замуте.")
        if any(v.get("user_id") == uid for v in B.POLICE_ENCOUNTERS.values()):
            raise ApiError("Тебя уже приняли копы — разберись с ними.")
        if econ["balance"] < 60:
            raise ApiError("Для замута нужно минимум 60 напасов.")
        error = reserve_zamut(econ, B.now_local().timestamp())
        if error:
            raise ApiError(error)
        breakdown = Contacts(B).departure(uid)
        if breakdown:
            await self._save()
            return {'outcome': 'breakdown', 'msg': breakdown, 'kind': 'err'}
        B.ACTIVE_ZAMUTS.add(uid)
        try:
            econ["balance"] -= 60
            await self._save()
            items, pet = econ.get("items", []), B._pet_defaults(econ)
            wait = B.get_zamut_wait_seconds(items, econ)
            chance = min(95, B.get_zamut_win_chance(items, econ) + B._pet_bonus(pet))
            if wait:
                await asyncio.sleep(wait)
            if random.random() < max(0.04, min(0.30, 0.10 - int(econ.get("reputation", 0)) * 0.001)):
                enc = os.urandom(4).hex()
                B.POLICE_ENCOUNTERS[enc] = {"user_id": uid, "created_ts": time.time()}
                if len(B.POLICE_ENCOUNTERS) > 150:
                    B.POLICE_ENCOUNTERS.pop(next(iter(B.POLICE_ENCOUNTERS)), None)
                try:
                    self.B.adjust_wanted(econ, 12)
                except Exception:
                    pass
                return {"outcome": "police", "msg": "🚨 Облава! Тебя поймала полиция. Розыск +12.", "kind": "err"}
            if random.random() < (100 - chance) / 100.0:
                await self._save()
                try:
                    self.B.adjust_wanted(econ, 2)
                except Exception:
                    pass
                return {"outcome": "fail", "msg": "❌ Ненаход. 60 напасов улетели в трубу.", "kind": "err"}
            base_profit = zamut_profit(random.randint(*ZAMUT_REWARD), econ)
            priv = B.privilege_multipliers(econ)
            profit = int(base_profit * priv.get("farm", 1.0))
            mega = False
            if priv.get("mega_chance", 0) and random.random() < priv["mega_chance"]:
                profit *= 3
                mega = True
            econ["balance"] += profit
            econ["authority"] += zamut_authority(items, econ)
            econ["zamuts_done"] = int(econ.get("zamuts_done", 0)) + 1
            foreign = [p for p in B._territories().values() if p.get("clan_id") and p.get("clan_id") != econ.get("clan_id")]
            if foreign:
                owner = B.get_clan(random.choice(foreign).get("clan_id"))
                if owner:
                    owner["balance"] = int(owner.get("balance", 0)) + max(1, int(profit * 0.05))
            found=lucky_find(B,uid)
            if found:news(B,f"🧩 {B.get_player_name(self._user(tg))} нашёл редкую вещь: {found}.")
            q = B.add_quest_progress(econ, "zamuts", 1)
            B.add_quest_progress(econ, "earn", profit)
            await self._save()
            return {"outcome": "win", "profit": profit, "kind": "win",
                    "msg": f"🔥 Замут прошёл: +{profit} напасов, +{zamut_authority(items, econ)} авторитета." + (f" {q}" if q else "") + (f" 🧩 Находка: {found}" if found else "")}
        finally:
            B.ACTIVE_ZAMUTS.discard(uid)

    async def act_police(self, tg, b):
        B, econ, uid = self.B, self._econ(tg), int(tg["id"])
        enc, action = str(b.get("enc", "")), str(b.get("action", ""))
        if B.POLICE_ENCOUNTERS.get(enc, {}).get("user_id") != uid:
            raise ApiError("Эта облава уже закончилась.")
        a0, b0 = int(econ["authority"]), int(econ["balance"])
        pct = lambda v, p: max(1, int(round(v * p))) if v > 0 else 0
        if action == "shoot" and "glock" not in econ["items"]:
            raise ApiError("Нужен Glock — купи его в магазине.")
        if action not in ("run", "shoot", "snitch"):
            raise ApiError("Неизвестное действие.")
        B.POLICE_ENCOUNTERS.pop(enc, None)
        if action == "snitch":
            gain, lost = capped_percent(b0, .02, 100), pct(a0, 0.15)
            econ["balance"], econ["authority"] = b0 + gain, max(0, a0 - lost)
            msg, kind = f"🐀 Сдал кентов: +{gain} напасов, −{lost} авторитета.", "err"
        elif random.random() < (0.60 if action == "shoot" else 0.55):
            ga, gb = (capped_percent(a0, .05, 100), capped_percent(b0, .03, 200)) if action == "shoot" else (0, 0)
            econ["authority"], econ["balance"] = a0 + ga, b0 + gb
            msg = f"🔫 Перестрелка выиграна: +{ga} авторитета, +{gb} напасов." if action == "shoot" else "🏃 Ушёл дворами, всё сохранил!"
            kind = "win"
        else:
            la, lb = capped_percent(a0, .05, 100), capped_percent(b0, .06, 500)
            econ["authority"], econ["balance"] = max(0, a0 - la), max(0, b0 - lb)
            msg, kind = f"🚔 Повязали: −{la} авторитета, −{lb} напасов.", "err"
        await self._save()
        return {"msg": msg, "kind": kind}

    # ----- мультиплеер: комнаты, коды, приглашения (kumar_rooms) -----------
    def _rooms(self):
        if not hasattr(self, "_room_mgr"):
            from kumar_rooms import RoomManager
            self._room_mgr = RoomManager()
        return self._room_mgr

    def _room_view(self, room):
        if not room:
            return None
        B = self.B
        return {
            "code": room.code,
            "game": room.game,
            "game_title": ROOM_GAMES.get(room.game, room.game),
            "host_id": room.host_id,
            "max_players": ROOM_CAPACITY(room.game),
            "players": [{"id": p, "name": _html.escape(B.resolve_user_display_name(str(p)))} for p in room.players],
            "pending": [{"id": t, "name": _html.escape(B.resolve_user_display_name(str(t)))} for t in room.invites],
        }

    def _room_state(self, uid):
        mgr = self._rooms()
        B = self.B
        invites = []
        for inv in mgr.invites_for(uid):
            invites.append({
                "code": inv["code"], "game": inv["game"],
                "game_title": ROOM_GAMES.get(inv["game"], inv["game"]),
                "from_id": inv["from"],
                "from_name": _html.escape(B.resolve_user_display_name(str(inv["from"]))),
            })
        return {"room": self._room_view(mgr.current(uid)), "invites": invites, "me": uid}

    async def get_rooms(self, tg, _):
        return {"ok": True, **self._room_state(int(tg["id"]))}

    async def act_rooms(self, tg, body):
        from kumar_rooms import RoomError
        B, uid = self.B, int(tg["id"])
        mgr = self._rooms()
        action = str(body.get("action") or "")
        try:
            if action == "create":
                mgr.create(uid, str(body.get("game") or ""))
                msg = "Комната создана. Передай код второму игроку или пригласи из поиска."
            elif action == "join":
                mgr.join(uid, str(body.get("code") or ""))
                msg = "Ты в комнате."
            elif action == "accept":
                mgr.accept(uid, str(body.get("code") or ""))
                msg = "Приглашение принято."
            elif action == "decline":
                mgr.decline(uid, str(body.get("code") or ""))
                msg = "Приглашение отклонено."
            elif action == "leave":
                mgr.leave(uid)
                msg = "Ты вышел из комнаты."
            elif action == "invite":
                target = _int(body.get("target"), 1)
                room = mgr.invite(uid, target)
                msg = "Приглашение отправлено."
                await self._send_room_invite(room, uid, target)
            else:
                raise ApiError("Неизвестное действие.")
        except RoomError as e:
            raise ApiError(str(e)) from e
        return {"msg": msg, **self._room_state(uid)}

    async def _send_room_invite(self, room, from_uid, to_uid):
        """Telegram-уведомление с кнопкой: открывает мини-апп сразу в комнате."""
        B = self.B
        from_name = _html.escape(B.resolve_user_display_name(str(from_uid)))
        game = ROOM_GAMES.get(room.game, room.game)
        text = (f"🎮 <b>{from_name}</b> приглашает тебя в мультиплеер: <b>{_html.escape(game)}</b>.\n"
                f"Код комнаты: <code>{room.code}</code>. Приглашение действует 10 минут.")
        markup = None
        base = getattr(B, "WEBAPP_URL", "") or ""
        if base.startswith("https://"):
            try:
                from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo
                markup = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
                    text="🎮 Принять и войти",
                    web_app=WebAppInfo(url=f"{base}/app?room={room.code}"))]])
            except Exception:
                markup = None
        try:
            await asyncio.wait_for(B.bot.send_message(chat_id=to_uid, text=text,
                                                      parse_mode="HTML", reply_markup=markup), timeout=3)
        except Exception:
            # доставка best-effort: приглашение всё равно видно в мини-аппе
            pass

    # ----- нарды: соло против бота и партия в комнате (kumar_nards) -------
    def _nards_store(self):
        if not hasattr(self, "_nards"):
            self._nards = {}
        return self._nards

    def _nards_match(self, uid):
        """Активная партия игрока: последняя начатая (соло или в комнате)."""
        store = self._nards_store()
        if not hasattr(self, "_nards_active"):
            self._nards_active = {}
        key = self._nards_active.get(uid)
        if key is None:
            room = self._rooms().current(uid)
            key = ("room", room.code) if room else None
        return store.get(key) if key else None

    def _nards_view(self, uid, match):
        if not match:
            return None
        B = self.B
        view = match.view(uid)
        view["names"] = {seat: ("Бот" if owner == "bot" else _html.escape(B.resolve_user_display_name(str(owner))))
                         for seat, owner in match.seats.items()}
        view["mode"] = "solo" if "bot" in match.seats.values() else "multi"
        return view

    async def get_nards(self, tg, _):
        uid = int(tg["id"])
        return {"ok": True, "nards": self._nards_view(uid, self._nards_match(uid))}

    async def act_nards(self, tg, body):
        from kumar_nards import NardsMatch, NardsError
        uid = int(tg["id"])
        action = str(body.get("action") or "")
        store = self._nards_store()
        msg = ""
        try:
            if action == "solo":
                match = NardsMatch({"white": uid, "black": "bot"})
                store[("solo", uid)] = match
                self._nards_store()
                self._nards_active = getattr(self, "_nards_active", {})
                self._nards_active[uid] = ("solo", uid)
                msg = "Новая партия против бота. Бросай кубики за начало."
            elif action == "start":
                room = self._rooms().current(uid)
                if not room or room.game != "nards":
                    raise ApiError("Сначала создай комнату для нард.")
                if room.host_id != uid:
                    raise ApiError("Партию запускает создатель комнаты.")
                if len(room.players) < 2:
                    raise ApiError("Нужен второй игрок в комнате.")
                guest = next(p for p in room.players if p != uid)
                match = NardsMatch({"white": uid, "black": guest})
                store[("room", room.code)] = match
                self._nards_active = getattr(self, "_nards_active", {})
                for pid in room.players:
                    self._nards_active[pid] = ("room", room.code)
                msg = "Партия началась. Бросайте кубики за начало."
            elif action in ("roll", "move"):
                match = self._nards_match(uid)
                if not match:
                    raise ApiError("Партия не найдена. Начни новую.")
                if action == "roll":
                    match.roll(uid)
                else:
                    frm = body.get("from")
                    to = body.get("to")
                    frm = "bar" if frm == "bar" else _int(frm, 1, 24)
                    to = "off" if to == "off" else _int(to, 1, 24)
                    match.move(uid, frm, to)
            else:
                raise ApiError("Неизвестное действие.")
        except NardsError as e:
            raise ApiError(str(e)) from e
        return {"ok": True, "msg": msg, "nards": self._nards_view(uid, match)}

    # ----- дурак: соло против бота или партия в комнате (kumar_durak) -----
    DURAK_SKINS = {
        "default": {"price": 0, "tier": 0},
        "silver": {"price": 500_000, "tier": 0},
        "gold": {"price": 1_000_000, "tier": 0},
        "ruby": {"price": 5_000_000, "tier": 0},
        "mythic": {"price": 15_000_000, "tier": 0},
        "support": {"price": 0, "tier": 1},
        "diamond": {"price": 0, "tier": 2},
        "royal": {"price": 0, "tier": 3},
        "legendary": {"price": 0, "tier": 4},
    }

    def _econ_of(self, uid):
        return self.B.get_user_economy(int(uid))

    def _durak_view(self, uid, match):
        if not match:
            return None
        B = self.B
        seat = match.seat_of(uid)
        if seat is None:
            return None
        view = match.view(seat)
        names = {str(s): ("Бот" if owner == "bot" else _html.escape(B.resolve_user_display_name(str(owner))))
                 for s, owner in match.seats.items()}
        for item in view["chat"]:
            item["name"] = names.get(str(item["seat"]), "")
        for opp in view["opponents"]:
            opp["name"] = names.get(str(opp["seat"]), "")
        view["names"] = names
        view["mode"] = "solo" if "bot" in match.seats.values() else "multi"
        view["stars_credit"] = int(self._econ_of(uid).get("stars_credit", 0) or 0)
        view["emote_list"] = [{"key": k, "text": v} for k, v in DU.EMOTES.items()]
        econ = self._econ_of(uid)
        owned = econ.get("durak_skins")
        if not isinstance(owned, list) or not owned:
            owned = ["default"]
        if "default" not in owned:
            owned = ["default"] + list(owned)
        view["owned_skins"] = owned
        view["selected_skin"] = str(econ.get("durak_skin") or "default")
        try:
            from kumar_identity import donor_tier_of
            view["donor_tier"] = int(donor_tier_of(self.B, uid) or 0)
        except Exception:
            view["donor_tier"] = 0
        return view

    def _durak_check_napas(self, match, me):
        amount = int(match.stake["amount"])
        for seat, owner in match.seats.items():
            if owner == "bot":
                continue
            if int(self._econ_of(owner).get("balance", 0) or 0) < amount:
                who = "у тебя" if owner == me else "у соперника"
                raise ApiError(f"Не хватает напасов на ставку {amount}: {who}.")

    def _durak_begin_napas(self, match, me, now):
        self._durak_check_napas(match, me)
        amount = int(match.stake["amount"])
        for seat, owner in match.seats.items():
            if owner != "bot":
                _tx_debit(self._econ_of(owner), amount, reason="Дурак: ставка", now=now)
        match.begin()

    async def _durak_pay(self, uid, match, now):
        seat = match.seat_of(uid)
        if seat is None or match.status != "await_pay" or match.paid[seat]:
            raise ApiError("Ставка уже внесена или не нужна.")
        amount = int(match.stake["amount"])
        econ = self._econ_of(uid)
        credit = int(econ.get("stars_credit", 0) or 0)
        if credit >= amount:
            econ["stars_credit"] = credit - amount
            match.mark_paid(seat, f"credit:{match.id}:{seat}")
            DU.try_begin(match)
            return "Ставка списана с твоего звёздного кредита."
        try:
            from aiogram.types import LabeledPrice
            await asyncio.wait_for(self.B.bot.send_invoice(
                chat_id=uid, title="Ставка за дурака",
                description=f"Ставка {amount} ⭐ в партии «Дурак». Выигрыш идёт на звёздный кредит.",
                payload=DU.stars_payload(match, uid), currency="XTR",
                prices=[LabeledPrice(label="Ставка", amount=amount)], provider_token=""), timeout=5)
        except Exception as exc:
            print(f"[durak] invoice error for {uid}: {exc!r}")
            raise ApiError("Не удалось отправить счёт. Сначала открой @KNapasovich_bot и нажми /start, затем повтори.")
        return "Счёт на ставку отправлен в личный чат с ботом. Оплати его там."

    def _durak_cancel(self, match):
        """Отмена до старта: внесённые Stars возвращаются на звёздный кредит (без возврата в Telegram)."""
        paid = match.cancel()
        amount = int(match.stake["amount"]) if match.stake else 0
        for seat in paid:
            owner = match.seats[seat]
            econ = self._econ_of(owner)
            econ["stars_credit"] = int(econ.get("stars_credit", 0) or 0) + amount

    async def _durak_settle(self, match):
        """Расчёт один раз: выигравшие делят банк минус комиссию, при ничьей ставки возвращаются."""
        if match.settled or match.winner is None or not match.stake:
            return
        match.settled = True
        currency = match.stake["currency"]
        reason = "Дурак: возврат ставки" if match.winner == "draw" else "Дурак: выигрыш"
        now = self._move_now()
        for seat, gain in match.settlement().items():
            owner = match.seats[seat]
            if owner == "bot" or gain <= 0:
                continue          # бот играет на казну: его выигрыш никому не начисляем
            econ = self._econ_of(owner)
            if currency == "napas":
                _tx_credit(econ, gain, reason=reason, now=now)
            else:
                econ["stars_credit"] = int(econ.get("stars_credit", 0) or 0) + gain
        await self._save()

    def _durak_msg(self, match, seat):
        if match.winner is None:
            return ""
        res = match.outcome(seat)
        if res == "win":
            return "🏆 Ты выиграл партию!"
        if res == "lose":
            return "🃏 Ты остался дураком."
        return "🤝 Ничья: карты кончились у всех." if match.winner == "draw" else "Партия окончена."

    async def get_durak(self, tg, _):
        uid = int(tg["id"])
        match = DU.current_match(uid)
        if match and match.status == "active":
            match.run_bots()                 # дотягиваем ходы бота, если они ещё не сделаны
            await self._durak_settle(match)
        view = self._durak_view(uid, match)
        if view is None:
            # нет активной партии — всё равно отдаём скины и тир для экрана настройки
            econ = self._econ_of(uid)
            owned = econ.get("durak_skins")
            if not isinstance(owned, list) or not owned:
                owned = ["default"]
            if "default" not in owned:
                owned = ["default"] + list(owned)
            try:
                from kumar_identity import donor_tier_of
                tier = int(donor_tier_of(self.B, uid) or 0)
            except Exception:
                tier = 0
            view = {
                "owned_skins": owned,
                "selected_skin": str(econ.get("durak_skin") or "default"),
                "donor_tier": tier,
                "stars_credit": int(econ.get("stars_credit", 0) or 0),
                "status": None,
            }
        return {"ok": True, "durak": view}

    async def act_durak(self, tg, body):
        uid = int(tg["id"])
        action = str(body.get("action") or "")
        now = self._move_now()
        msg = ""
        try:
            if action in ("solo", "start"):
                if action == "solo":
                    key, seats = ("solo", uid), {0: uid, 1: "bot"}
                else:
                    room = self._rooms().current(uid)
                    if not room or room.game != "durak":
                        raise ApiError("Сначала создай комнату для дурака.")
                    if room.host_id != uid:
                        raise ApiError("Партию запускает создатель комнаты.")
                    if len(room.players) < DU.MIN_PLAYERS:
                        raise ApiError("Нужен хотя бы второй игрок в комнате.")
                    key, seats = ("room", room.code), dict(enumerate(room.players))
                DU.forget_stale()
                old = DU.MATCHES.get(DU.ACTIVE.get(key) or "")
                if old is not None and old.status == "await_pay":
                    self._durak_cancel(old)
                match = DU.DurakMatch(seats, deck_size=body.get("deck", 36),
                                      transfer=bool(body.get("transfer")), cheat=bool(body.get("cheat")),
                                      stake=body.get("stake"), rng=random.Random())
                if match.stake is None:
                    match.begin()
                    msg = "Партия началась. Ходи, если твоя очередь."
                elif match.stake["currency"] == "napas":
                    self._durak_begin_napas(match, uid, now)
                    msg = "Партия началась. Ставки внесены."
                else:
                    msg = "Партия создана. Внеси ставку Stars, чтобы начать."
                DU.register_match(key, match, seats.values())
                if match.status == "active":
                    match.run_bots()         # бот может ходить первым
                    await self._durak_settle(match)
            elif action == "pay":
                match = DU.current_match(uid)
                if not match or match.status != "await_pay":
                    raise ApiError("Ставку сейчас вносить не нужно.")
                msg = await self._durak_pay(uid, match, now)
            elif action == "cancel":
                match = DU.current_match(uid)
                if not match or match.status != "await_pay":
                    raise ApiError("Отменять пока нечего.")
                self._durak_cancel(match)
                msg = "Партия отменена. Внесённые Stars — на звёздном кредите."
            elif action == "emote":
                match = DU.current_match(uid)
                seat = match.seat_of(uid) if match else None
                if seat is None:
                    raise ApiError("Реакции доступны в партии.")
                match.emote(seat, body.get("key"))
            elif action in ("play", "take", "pass", "transfer", "accuse"):
                match = DU.current_match(uid)
                if not match:
                    raise ApiError("Партия не найдена. Начни новую.")
                seat = match.seat_of(uid)
                if seat is None:
                    raise ApiError("Ты не игрок этой партии.")
                if action == "play":
                    move = {"type": "attack" if match.phase == "attack" else "defend"}
                    move.update(card=body.get("card"), fd=bool(body.get("fd")))
                elif action == "transfer":
                    move = {"type": "transfer", "card": body.get("card"), "fd": bool(body.get("fd"))}
                else:
                    move = {"type": action}
                match.act(seat, move)
                match.run_bots()
                await self._durak_settle(match)
                msg = self._durak_msg(match, seat)
            elif action == "skin_buy":
                skin = str(body.get("skin") or "")
                info = self.DURAK_SKINS.get(skin)
                if not info or info["price"] <= 0 or info["tier"] > 0:
                    raise ApiError("Это оформление нельзя купить за напасы.")
                econ = self._econ_of(uid)
                owned = econ.get("durak_skins")
                if not isinstance(owned, list):
                    owned = ["default"]
                if skin in owned:
                    raise ApiError("Оформление уже куплено.")
                price = int(info["price"])
                if int(econ.get("balance", 0) or 0) < price:
                    raise ApiError(f"Не хватает напасов: нужно {price}.")
                _tx_debit(econ, price, reason=f"Дурак: оформление {skin}", now=now)
                owned = list(owned)
                if "default" not in owned:
                    owned.insert(0, "default")
                owned.append(skin)
                econ["durak_skins"] = owned
                econ["durak_skin"] = skin
                await self._save()
                msg = f"Оформление «{skin}» куплено и выбрано."
            elif action == "skin_select":
                skin = str(body.get("skin") or "default")
                info = self.DURAK_SKINS.get(skin)
                if not info:
                    raise ApiError("Неизвестное оформление.")
                econ = self._econ_of(uid)
                owned = econ.get("durak_skins")
                if not isinstance(owned, list):
                    owned = ["default"]
                try:
                    from kumar_identity import donor_tier_of
                    tier = int(donor_tier_of(self.B, uid) or 0)
                except Exception:
                    tier = 0
                if skin not in owned and not (info["tier"] > 0 and tier >= info["tier"]):
                    raise ApiError("Оформление недоступно.")
                econ["durak_skin"] = skin
                await self._save()
                msg = "Оформление выбрано."
            else:
                raise ApiError("Неизвестное действие.")
        except (DU.DurakError, TxError) as e:
            raise ApiError(str(e)) from e
        view = self._durak_view(uid, DU.current_match(uid))
        if view is None:
            econ = self._econ_of(uid)
            owned = econ.get("durak_skins")
            if not isinstance(owned, list) or not owned:
                owned = ["default"]
            try:
                from kumar_identity import donor_tier_of
                tier = int(donor_tier_of(self.B, uid) or 0)
            except Exception:
                tier = 0
            view = {
                "owned_skins": owned if "default" in owned else ["default"] + list(owned),
                "selected_skin": str(econ.get("durak_skin") or "default"),
                "donor_tier": tier,
                "stars_credit": int(econ.get("stars_credit", 0) or 0),
                "status": None,
            }
        return {"ok": True, "msg": msg, "durak": view}

    # ----- мультиплеер LG: смена на двоих (метки + конвейер, роли меняются) -----
    def _lg_store(self):
        if not hasattr(self, "_lg_rooms"):
            self._lg_rooms = {}
        return self._lg_rooms

    def _lg_session(self, uid):
        room = self._rooms().current(uid)
        if not room or room.game != "lg":
            return None, None
        return room, self._lg_store().get(room.code)

    def _lg_view(self, uid, room, session):
        if not session:
            return {"started": False}
        B = self.B
        now = B.now_local().timestamp()
        st = session.state()
        names = {str(p): _html.escape(B.resolve_user_display_name(str(p))) for p in room.players}
        role = session.role(uid, now) or ""
        mine = session.pos.get(uid, (260.0, 180.0))
        partner = None
        for p in room.players:
            if p != uid:
                pp = session.pos.get(p, (260.0, 180.0))
                partner = {"name": names.get(str(p), ""), "x": pp[0], "y": pp[1],
                           "role": session.role(p, now) or ""}
        left = SWAP_SECONDS - ((now - (session.started_ts or now)) % SWAP_SECONDS)
        return {
            "started": True,
            "spots": st["spots"] if role == ROLE_SWEEP else [],
            "scores": st["scores"], "names": names,
            "my_role": role, "swap_index": session.swaps(now),
            "next_swap_in": round(left, 1),
            "me": {"x": mine[0], "y": mine[1]},
            "partner": partner,
            "conveyor": {"x": CONVEYOR[0], "y": CONVEYOR[1], "r": CONVEYOR_RADIUS},
            "loading": uid in session.loading,
            "load_seconds": LOAD_SECONDS,
            "loads": int(session.loads.get(uid, 0)),
        }

    async def get_lg_room(self, tg, _):
        uid = int(tg["id"])
        room, session = self._lg_session(uid)
        if not room:
            return {"ok": True, "lg_room": None}
        return {"ok": True, "lg_room": self._lg_view(uid, room, session)}

    async def act_lg_room(self, tg, body):
        from kumar_lg_room import LGRoom, LGRoomError
        B, uid = self.B, int(tg["id"])
        action = str(body.get("action") or "")
        room, session = self._lg_session(uid)
        if not room:
            raise ApiError("Сначала создай комнату для LG.")
        now = B.now_local().timestamp()

        if action == "start":
            if room.host_id != uid:
                raise ApiError("Смену запускает создатель комнаты.")
            if len(room.players) < 2:
                raise ApiError("Нужен второй игрок в комнате.")
            fresh = LGRoom()
            fresh.start(list(room.players), now)
            self._lg_store()[room.code] = fresh
            return {"ok": True, "msg": "Смена началась! Один подметает, другой работает на конвейере. Мастер меняет местами каждую минуту.",
                    "lg_room": self._lg_view(uid, room, fresh)}
        if not session:
            raise ApiError("Смена ещё не началась.")

        if action in ("move", "sync"):
            try:
                session.move(uid, body.get("x"), body.get("y"))
            except LGRoomError as e:
                if action == "move":
                    raise ApiError(str(e)) from e
            if action == "sync":
                return {"ok": True, "lg_room": self._lg_view(uid, room, session)}
            return {"ok": True}

        econ = self._econ(tg)
        day_key = B.now_local().date().isoformat()

        if action == "load_start":
            try:
                session.load_start(uid, now)
            except LGRoomError as e:
                raise ApiError(str(e)) from e
            return {"ok": True, "lg_room": self._lg_view(uid, room, session)}

        if action == "load_done":
            if econ.get("lg_conv_day") != day_key:
                econ["lg_conv_day"] = day_key
                econ["lg_conv_daily"] = 0
            if int(econ.get("lg_conv_daily", 0)) >= 120:
                raise ApiError("На сегодня лимит загрузок исчерпан (120). Приходи завтра.")
            try:
                reward = session.load_done(uid, now)
            except LGRoomError as e:
                raise ApiError(str(e)) from e
            econ["balance"] = max(0, int(econ.get("balance", 0))) + reward
            econ["lg_conv_daily"] = int(econ.get("lg_conv_daily", 0)) + 1
            econ["lg_last_ts"] = now
            await self._save()
            return {"ok": True, "msg": f"🚚 Загрузил на конвейере: +{reward} напасов", "kind": "win",
                    "lg_room": self._lg_view(uid, room, session)}

        if action != "claim":
            raise ApiError("Неизвестное действие LG.")
        if econ.get("lg_day") != day_key:
            econ["lg_day"] = day_key
            econ["lg_daily"] = 0
        if int(econ.get("lg_daily", 0)) >= 120:
            raise ApiError("На сегодня лимит подметания исчерпан (120 меток). Приходи завтра.")
        try:
            spot = session.claim(uid, _int(body.get("spot"), 1), now)
        except LGRoomError as e:
            raise ApiError(str(e)) from e
        reward = 200
        econ["balance"] = max(0, int(econ.get("balance", 0))) + reward
        econ["lg_last_ts"] = now
        econ["lg_daily"] = int(econ.get("lg_daily", 0)) + 1
        await self._save()
        return {"ok": True, "msg": f"🧹 +{reward} напасов: {spot['name']}", "kind": "win",
                "lg_room": self._lg_view(uid, room, session)}

    # ----- мультиплеер склада: одна смена на двоих, общая коробка ----------
    def _wh_store(self):
        if not hasattr(self, "_wh_rooms"):
            self._wh_rooms = {}
        return self._wh_rooms

    def _wh_session(self, uid):
        room = self._rooms().current(uid)
        if not room or room.game != "warehouse":
            return None, None
        store = self._wh_store()
        if room.code not in store:
            store[room.code] = WarehouseRoom()
        return room, store[room.code]

    def _wh_view(self, uid, room, session):
        v = session.view(uid, list(room.players))
        if v["partner"]:
            pid = v["partner"].pop("uid")
            v["partner"]["name"] = _html.escape(self.B.resolve_user_display_name(str(pid)))
        return v

    async def get_wh_room(self, tg, _):
        uid = int(tg["id"])
        room, session = self._wh_session(uid)
        if not room or len(room.players) < 2:
            return {"ok": True, "wh_room": None}
        return {"ok": True, "wh_room": self._wh_view(uid, room, session)}

    async def act_wh_room(self, tg, body):
        B, uid = self.B, int(tg["id"])
        action = str(body.get("action") or "")
        room, session = self._wh_session(uid)
        if not room:
            raise ApiError("Сначала создай комнату для склада.")
        if len(room.players) < 2:
            raise ApiError("Нужен второй игрок в комнате.")
        now = B.now_local().timestamp()
        if action in ("move", "sync"):
            try:
                session.move(uid, body.get("x"), body.get("z"), now)
            except WarehouseError as e:
                if action == "move":
                    raise ApiError(str(e)) from e
            if action == "sync":
                return {"ok": True, "wh_room": self._wh_view(uid, room, session)}
            return {"ok": True}
        if action not in ("take", "put"):
            raise ApiError("Неизвестное действие склада.")
        try:
            reward, msg = session.act(uid, action, list(room.players), now)
        except WarehouseError as e:
            raise ApiError(str(e)) from e
        if reward:
            economy = self._econ(tg)
            try:
                from kumar_tx import credit
                credit(economy, reward, reason="Склад вдвоём: коробка", now=now)
            except Exception:
                economy["balance"] = int(economy.get("balance", 0)) + reward
            await self._save()
        return {"ok": True, "msg": msg, "kind": "win" if reward else "ok",
                "wh_room": self._wh_view(uid, room, session)}

    async def act_casino(self, tg, b):
        B, econ = self.B, self._econ(tg)
        color = str(b.get("color", ""))
        bet = _int(b.get("bet"), 1)
        if color not in ("red", "black", "green"):
            raise ApiError("Выбери цвет.")
        if econ["balance"] < bet:
            raise ApiError("Не хватает напасов на ставку.")
        priv = B.privilege_multipliers(econ)
        econ["balance"] -= bet
        r = random.random()
        # Premium+ slight edge on win chance already in zamut; for casino use minigame_win as soft edge
        edge = float(priv.get("minigame_win", 0)) * 0.5
        landed = "red" if r < 0.4865 else "black" if r < 0.973 else "green"
        won = landed == color
        # Small bias: re-roll loss with edge probability for premium
        if not won and edge and random.random() < edge:
            won = True
            landed = color
        profit = (bet * (GREEN_MULTIPLIER - 1) if landed == "green" else bet) if won else 0
        extra = ""
        if won:
            # 15% chance to double win for premium+
            if priv.get("status_label") in ("premium", "god") and random.random() < 0.15:
                profit *= 2
                extra = " ✨ Удвоение выигрыша!"
            econ["balance"] += bet + profit
        else:
            # Insurance: up to 2 loss insurances/day for premium — return 70% of stake
            day_key = B.now_local().date().isoformat()
            if econ.get("insure_day") != day_key:
                econ["insure_day"] = day_key
                econ["insure_used"] = 0
            if priv.get("status_label") in ("premium", "god") and int(econ.get("insure_used", 0)) < 2:
                refund = int(bet * 0.70)
                econ["balance"] += refund
                econ["insure_used"] = int(econ.get("insure_used", 0)) + 1
                extra = f" 🛡️ Страховка вернула {refund} (осталось {2 - econ['insure_used']}/2)"
        B.CASINO_BETS[int(tg["id"])] = bet
        await self._save()
        names = {"red": "красное", "black": "чёрное", "green": "зелёное"}
        return {"landed": landed, "won": won, "kind": ("jackpot" if landed == "green" else "win") if won else "err",
                "msg": f"Выпало {names[landed]}: " + (f"+{profit} напасов!{extra}" if won else f"−{bet} напасов.{extra}")}

    # ---------------- Движ: Crash и Mines (логика в kumar_moves) ----------------
    def _move_now(self):
        return self.B.now_local().timestamp()

    async def get_crash(self, tg, _):
        econ = self._econ(tg)
        was_active = bool(econ.get("crash_round"))
        v = KM.crash_view(econ, self._move_now())
        if was_active and not v["active"]:
            await self._save()          # раунд завершился по времени — фиксируем результат
        return {"ok": True, "crash": v}

    async def _move_push(self, econ, uid, titles):
        """Достижение: инбокс приложения и личка в Telegram. Настройки «Достижения» учитываются."""
        if not titles:
            return
        from kumar_notify import push, _allowed
        for t in titles:
            push(self.B, uid, kind="achievement", title=f"🏅 Достижение: {t}",
                 text="Открыто в Кумаре. Загляни в профиль.", ref=t)
        bot = getattr(self.B, "bot", None)
        if bot is None or not _allowed(econ, "achievement"):
            return
        for t in titles:
            try:
                await asyncio.wait_for(bot.send_message(chat_id=uid, text=f"🏅 Новое достижение: {t}\nОткрыто в Кумаре. Загляни в профиль."), timeout=3)
            except Exception:
                pass

    async def act_crash(self, tg, b):
        econ, now = self._econ(tg), self._move_now()
        action = str(b.get("action") or "")
        try:
            if action == "wait":
                # Долгий запрос: держим его до момента взрыва на сервере (не дольше 20 с),
                # чтобы клиент получил результат в момент взрыва, а не на следующем опросе.
                rnd = econ.get("crash_round")
                if rnd and str(b.get("id") or "") == rnd["id"]:
                    due = KM.crash_due(rnd) - now
                    if due > 0:
                        await asyncio.sleep(min(due + 0.05, CRASH_WAIT_MAX))
                    now = self._move_now()
                res = {"ok": True, "kind": "ok", "crash": KM.crash_view(econ, now)}
            elif action == "start":
                v = KM.crash_start(econ, now, b.get("bet"), auto=b.get("auto"))
                res = {"ok": True, "kind": "ok", "msg": "🚀 Старт! Забирай, пока ракета летит.", "crash": v}
            elif action == "cashout":
                v = KM.crash_cashout(econ, now, b.get("id"))
                last = v.get("last") or {}
                res = {"ok": True, "kind": "win", "crash": v,
                       "msg": f"💰 Забрал ×{last.get('mult', 0):.2f}: +{int(last.get('payout', 0))} напасов"}
            else:
                raise ApiError("Неизвестное действие.")
        except (KM.MoveError, KM.TxError) as e:
            raise ApiError(str(e)) from e
        res["ach"] = KM.new_achievements(econ)
        await self._move_push(econ, int(tg["id"]), res["ach"])
        return res

    async def get_mines(self, tg, _):
        econ = self._econ(tg)
        was_active = bool(econ.get("mines_round"))
        v = KM.mines_view(econ, self._move_now())
        if was_active and not v["active"]:
            await self._save()
        return {"ok": True, "mines": v}

    async def act_mines(self, tg, b):
        econ, now = self._econ(tg), self._move_now()
        action = str(b.get("action") or "")
        try:
            if action == "start":
                v = KM.mines_start(econ, now, b.get("bet"), b.get("count"))
                res = {"ok": True, "kind": "ok", "msg": "💎 Поле открыто. Ищи алмазы.", "mines": v}
            elif action == "open":
                v = KM.mines_open(econ, now, b.get("id"), b.get("cell"))
                if v["active"]:
                    res = {"ok": True, "kind": "ok", "mines": v, "msg": ""}
                elif (v.get("last") or {}).get("won"):
                    res = {"ok": True, "kind": "win", "mines": v,
                           "msg": f"💎 Все алмазы найдены: +{int(v['last'].get('payout', 0))} напасов"}
                else:
                    res = {"ok": True, "kind": "err", "mines": v, "msg": "💥 Мина! Ставка сгорела."}
            elif action == "cashout":
                v = KM.mines_cashout(econ, now, b.get("id"))
                last = v.get("last") or {}
                res = {"ok": True, "kind": "win", "mines": v,
                       "msg": f"💰 Забрал ×{last.get('mult', 0):.2f}: +{int(last.get('payout', 0))} напасов"}
            elif action == "cancel":
                v = KM.mines_cancel(econ, now, b.get("id"))
                res = {"ok": True, "kind": "ok", "mines": v, "msg": "Раунд отменён, ставка возвращена."}
            else:
                raise ApiError("Неизвестное действие.")
        except (KM.MoveError, KM.TxError) as e:
            raise ApiError(str(e)) from e
        res["ach"] = KM.new_achievements(econ)
        await self._move_push(econ, int(tg["id"]), res["ach"])
        return res

    async def get_slots(self, tg, _):
        return {"ok": True, "slots": SL.view(self._econ(tg))}

    async def act_slots(self, tg, b):
        econ, uid = self._econ(tg), int(tg["id"])
        if str(b.get("action") or "") != "spin":
            raise ApiError("Неизвестное действие.")
        try:
            out = SL.spin(econ, self._move_now(), b.get("bet"), b.get("req"))
        except (SL.SlotsError, KM.TxError) as e:
            raise ApiError(str(e)) from e
        row = out["row"]
        if row["bonus"]:
            msg = f"🎁 Бонус! +{SL.FREE_SPINS_PER_BONUS} бесплатных спинов"
            kind = "win"
        elif row["kind"] == "lose":
            msg, kind = "", "ok"
        elif row["free"]:
            msg, kind = "", "ok"
        else:
            msg = f"🎰 {row['label']}: +{int(row['payout'])} напасов"
            kind = "win"
        titles = SL.new_achievements(econ) + KM.new_achievements(econ)
        await self._move_push(econ, uid, titles)
        return {"ok": True, "kind": kind, "msg": msg, "spin": row, "picks": out["picks"],
                "free_left": out["free_left"], "slots": SL.view(econ), "ach": titles}

    # ---------------- Жизнь Кумаргорода: голосование, мэр дня, слух дня ----------------
    def _cl_name(self, uid):
        try:
            return self.B.resolve_user_display_name(str(uid), with_prefix=True)
        except Exception:
            return str(uid)

    def _cl_tick(self, E, st, now):
        """Закрыть завершённые голосования и выдать слух/мэра дня. Возвращает True, если что-то изменилось."""
        news = (CL.resolve(st, now) + CL.daily(st, now, self._cl_name) + CL.world_tick(st, now)
                + FR.tick(st, now, self._cl_push))
        for text in news:
            E._news(st, now, text)
        return bool(news)

    def _cl_push(self, uids, title, text, ref):
        """Пуши пожара участникам города (через инбокс, с учётом настроек уведомлений)."""
        for uid in uids:
            try:
                NTF.push(self.B, uid, kind="evolution_event", title=title, text=text, ref=ref)
            except Exception:
                pass

    async def act_fire(self, tg, b):
        E, st, now = self._evo()
        uid = int(tg["id"])
        self._evo_accrue(E, st, now)
        econ = self._econ(tg)
        if str(b.get("action") or "") != "rescue":
            raise ApiError("Неизвестное действие.")

        def debit_cb(amount):
            return _tx_debit(econ, amount, reason="Пожар: спасение", now=now)
        try:
            r = FR.rescue(st, uid, b.get("amount"), now, debit_cb, str(b.get("req_id") or "")[:64])
        except (FR.FireError, E.EvolutionError, TxError) as e:
            raise ApiError(str(e)) from e
        if r.get("duplicate"):
            msg = "Это спасение уже учтено."
        elif r.get("out"):
            msg = "🔥 Пожар потушен! Значок «Спасатель» получают участники."
        else:
            msg = "Спасение засчитано."
        self._cl_tick(E, st, now)
        return {"ok": True, "msg": msg, "life": CL.view(st, now, uid, self._cl_name)}

    async def act_fair(self, tg, b):
        E, st, now = self._evo()
        uid = int(tg["id"])
        self._evo_accrue(E, st, now)
        econ = self._econ(tg)
        if str(b.get("action") or "") != "buy":
            raise ApiError("Неизвестное действие.")

        def debit_cb(amount):
            return _tx_debit(econ, amount, reason="Ярмарка", now=now)
        try:
            r = FA.buy(st, uid, str(b.get("item") or ""), now, debit_cb)
        except (FA.FairError, E.EvolutionError, TxError) as e:
            raise ApiError(str(e)) from e
        title = FA._BY_ID[r["item"]]["title"]
        return {"ok": True, "msg": f"Куплено: {title} за {r['price']} напасов.",
                "life": CL.view(st, now, uid, self._cl_name)}

    async def get_city_life(self, tg, _):
        E, st, now = self._evo()
        if self._cl_tick(E, st, now):
            await self._save()
        return {"ok": True, "life": CL.view(st, now, int(tg["id"]), self._cl_name)}

    async def act_city_life(self, tg, b):
        E, st, now = self._evo()
        if str(b.get("action") or "") != "vote":
            raise ApiError("Неизвестное действие.")
        try:
            CL.cast_vote(st, int(tg["id"]), str(b.get("option") or ""), now)
        except CL.LifeError as e:
            raise ApiError(str(e)) from e
        self._cl_tick(E, st, now)
        return {"ok": True, "msg": "Голос учтён.", "life": CL.view(st, now, int(tg["id"]), self._cl_name)}

    def _world_name(self, uid):
        """Имя игрока для Kumar World: сырое, экранирование делает фронт через esc()."""
        try:
            return str(self.B.resolve_user_display_name(str(uid), with_prefix=True))
        except TypeError:
            return str(self.B.resolve_user_display_name(str(uid)))

    def _world_titles(self, E):
        return {bid: f"{d['emoji']} {d['name']}" for bid, d in E.CATALOG.items()}

    def _world_snapshot(self, root, places, titles, uid, now, st):
        snap = KW.view(root, places, titles, uid, now, self._world_name, self._world_prices(st, places))
        snap.update(KWR.quests_view(root, uid, now))
        snap["market_catalog"] = [{"id": k, **v} for k, v in KW12.CATALOG.items()]
        snap["player_ledger"] = KW12.player_stats(root, uid)
        snap["home_detail"] = KWH.home_view(root, uid)
        KWJ.issue_tasks(root, uid, time.time())     # задания создаёт только сервер
        snap["jobs"] = KWJ.view(root, uid, time.time())
        return snap

    def _world_prices(self, st, places):
        return {"items": dict(KWE.ITEM_PRICES),
                "homes": {pid: KWE.home_price(st, pid) for pid in places}}

    def _world_places(self, st):
        """Открытые места = здания города с уровнем выше 0 (уровень 0 — руина)."""
        return {bid: b for bid, b in st["buildings"].items() if int(b.get("level", 0)) > 0}

    async def get_world(self, tg, _):
        E, st, now = self._evo()
        root, uid = self.B.get_global_data(), int(tg["id"])
        if KW.ensure_char(root, uid, self._world_places(st), now):
            await self._save()
        places = self._world_places(st)
        return {"ok": True, "world": self._world_snapshot(root, places, self._world_titles(E), uid, now, st)}

    async def act_world(self, tg, b):
        E, st, now = self._evo()
        root, uid = self.B.get_global_data(), int(tg["id"])
        places, titles = self._world_places(st), self._world_titles(E)
        KW.ensure_char(root, uid, places, now)
        action = str(b.get("action") or "")
        try:
            if action == "move":
                place = str(b.get("place") or "")
                KW.move(root, uid, place, places, now, titles)
                msg = f"Ты у: {titles.get(place, place)}"
            elif action == "avatar":
                KW.set_avatar(root, uid, str(b.get("avatar") or ""), now)
                msg = "Аватар обновлён."
            elif action == "checkout":
                result = KW12.checkout(root, st, self._econ(tg), uid, b.get("cart"), str(b.get("tx_id") or ""), now)
                msg = "Корзина оплачена." if not result.get("duplicate") else "Эта корзина уже оплачена."
            elif action == "consume_item":
                result = KW12.consume(root, uid, str(b.get("item") or ""), now)
                msg = "Предмет использован."
            elif action == "buy_item":
                r = KWE.buy_item(root, st, self._econ(tg), uid,
                                 str(b.get("item") or ""), str(b.get("tx_id") or ""), now)
                msg = "Куплено." if not r.get("duplicate") else "Эта покупка уже проведена."
            elif action == "claim_quest":
                KWR.claim_quest(root, self._econ(tg), uid, str(b.get("quest") or ""),
                                str(b.get("tx_id") or ""), now)
                msg = "Награда за задание получена."
            elif action == "claim_event":
                here = root["kumar_world"]["chars"].get(str(uid), {}).get("place")
                KWR.claim_event(root, self._econ(tg), uid, str(b.get("event") or ""),
                                str(b.get("tx_id") or ""), now, here)
                msg = "Награда за событие получена."
            elif action == "claim_job":
                r = KWJ.claim(root, self._econ(tg), uid, str(b.get("task") or ""),
                              str(b.get("tx_id") or ""), time.time())
                msg = f"Награда за работу: +{r['paid']} напасов." if not r.get("duplicate") else "Уже получено."
                if r.get("capped"):
                    msg += " Дневной лимит профессий почти исчерпан."
            elif action == "upgrade_home":
                r = KWH.upgrade_home(root, st, self._econ(tg), uid, str(b.get("tx_id") or ""), now)
                msg = "Дом улучшен." if not r.get("duplicate") else "Эта операция уже проведена."
            elif action == "place_furniture":
                KWH.place_furniture(root, uid, str(b.get("item") or ""), str(b.get("tx_id") or ""), now)
                msg = "Мебель установлена."
            elif action == "set_privacy":
                KWH.set_privacy(root, uid, str(b.get("privacy") or ""))
                msg = "Приватность обновлена."
            elif action == "move_furniture":
                KWH.move_furniture(root, uid, _int(b.get("index"), 0, KWH.MAX_FURNITURE - 1),
                                   _int(b.get("x"), 8, 92), _int(b.get("y"), 8, 92),
                                   _int(b.get("rotation"), 0, 359))
                msg = "Положение мебели сохранено."
            elif action == "add_friend":
                KWH.add_friend(root, uid, _int(b.get("uid"), 1))
                msg = "Игрок добавлен в друзья."
            elif action == "remove_friend":
                KWH.remove_friend(root, uid, _int(b.get("uid"), 1))
                msg = "Игрок удалён из друзей."
            elif action in ("bank_deposit", "bank_withdraw", "hospital_heal", "police_report"):
                char = root.get("kumar_world", {}).get("chars", {}).get(str(uid), {})
                required_place = {"bank_deposit": "bank", "bank_withdraw": "bank", "hospital_heal": "hospital", "police_report": "police"}[action]
                if char.get("place") != required_place:
                    raise KW.WorldError("Для этого действия нужно находиться в соответствующем здании.")
                if action.startswith("bank_"):
                    result = KWServices.bank(root, self._econ(tg), uid, action.removeprefix("bank_"),
                                      _int(b.get("amount"), 1, 1_000_000), str(b.get("tx_id") or ""), now)
                    msg = "Операция уже была проведена." if result.get("duplicate") else "Банковская операция выполнена."
                elif action == "hospital_heal":
                    result = KWServices.heal(root, self._econ(tg), uid, str(b.get("tx_id") or ""), now)
                    msg = "Лечение уже было проведено." if result.get("duplicate") else f"Здоровье восстановлено: +{result['restored']}."
                else:
                    result = KWServices.police_report(root, uid, b.get("text"), now)
                    msg = f"Обращение зарегистрировано: {result['report_id']}"
            elif action == "enter_public":
                place = str(b.get("place") or "")
                if place not in places:
                    raise KW.WorldError("Здание закрыто или недоступно.")
                char = root.get("kumar_world", {}).get("chars", {}).get(str(uid), {})
                if char.get("place") != place:
                    raise KW.WorldError("Сначала подойди к этому зданию на карте.")
                try:
                    interior = KWI.get_public_interior(place)
                except ValueError as exc:
                    raise KW.WorldError(str(exc)) from exc
                return {"ok": True, "msg": "", "interior": interior,
                        "world": self._world_snapshot(root, places, titles, uid, now, st)}
            elif action == "visit":
                v = KWH.visit_home(root, st, uid, int(b.get("uid") or 0))
                v["kind"] = "home"
                return {"ok": True, "msg": "", "visit": v,
                        "world": self._world_snapshot(root, places, titles, uid, now, st)}
            elif action == "trade":
                from kumar_world_trade import trade_item
                seller = _int(b.get("seller"), 1)
                price = _int(b.get("price"), 1, 1_000_000)
                r = trade_item(root, self._econ(tg), self.B.get_user_economy(seller), uid, seller,
                               str(b.get("item") or ""), price, str(b.get("tx_id") or ""), now, st)
                msg = "Покупка у игрока проведена." if not r.get("duplicate") else "Эта покупка уже проведена."
            elif action == "buy_home":
                r = KWE.buy_home(root, st, self._econ(tg), uid,
                                 str(b.get("place") or ""), str(b.get("tx_id") or ""), now)
                msg = "Дом куплен." if not r.get("duplicate") else "Эта покупка уже проведена."
            else:
                raise ApiError("Неизвестное действие.")
        except (KW.WorldError, KWE.WorldEconomyError, KWR.RewardError, KWH.HomeError, KWJ.JobError, KWServices.ServiceError, ValueError) as e:
            raise ApiError(str(e)) from e
        return {"ok": True, "msg": msg, "kind": "ok",
                "world": self._world_snapshot(root, places, titles, uid, now, st)}

    async def get_admin_world(self, tg, _):
        from kumar_admin_hub import AdminError
        from kumar_world_trade import admin_report
        try:
            rep = admin_report(self.B, int(tg["id"]), self.B.now_local().timestamp())
            root = self.B.get_global_data(); world = KW12._world(root)
            rep["police_reports"] = list(reversed(world.get("police_reports", [])))[:100]
            rep["wanted"] = world.get("police_wanted", {})
            rep["fines"] = list(reversed(world.get("police_fines", [])))[:100]
            return {"ok": True, "report": rep}
        except AdminError as e:
            raise ApiError(str(e), e.status) from e

    async def act_admin_world(self, tg, b):
        from kumar_admin_hub import AdminError, _require_admin, _log
        from kumar_world_trade import admin_grant_item
        action = str(b.get("action") or "")
        actor = int(tg["id"])
        try:
            if action == "grant_item":
                r = admin_grant_item(self.B, actor, _int(b.get("uid"), 1), str(b.get("item") or ""),
                                     _int(b.get("qty") or 1, 1, KW.MAX_QTY), str(b.get("reason") or ""))
                return {"ok": True, "msg": "Предмет выдан.", "kind": "ok", "bag": r["bag"]}
            _require_admin(self.B, actor)
            root = self.B.get_global_data(); target = _int(b.get("uid"), 1); now = self.B.now_local().timestamp()
            if action in ("wanted_add", "wanted_remove"):
                r = KW12.police_action(root, actor, action, target, now, reason=str(b.get("reason") or ""))
            elif action == "fine":
                r = KW12.fine(root, self.B.get_user_economy(target), actor, target,
                              _int(b.get("amount"), 1, 100000), str(b.get("reason") or ""), now)
            elif action == "resolve_report":
                r = KW12.resolve_report(root, actor, str(b.get("report_id") or ""),
                                        str(b.get("status") or "in_progress"), str(b.get("response") or ""))
            else: raise ApiError("Неизвестное действие Kumar World Admin.")
            _log(self.B, actor, "world_" + action, target_id=target, new=r, reason=str(b.get("reason") or ""))
            return {"ok": True, "msg": "Операция полиции выполнена.", "kind": "ok", "result": r}
        except AdminError as e: raise ApiError(str(e), e.status) from e
        except ValueError as e: raise ApiError(str(e)) from e

    async def act_pet_feed(self, tg, _):
        ok, msg = self.B._pet_feed(self._econ(tg))
        if not ok:
            raise ApiError(plain(msg))
        await self._save()
        return {"msg": plain(msg), "kind": "win"}

    async def act_pet_rename(self, tg, b):
        name = self.B._clean_pet_name(re.sub(r"[\x00-\x1f\x7f]", "", str(b.get("name", ""))))
        if len(name) < 2:
            raise ApiError("Кличка — минимум 2 символа.")
        self.B._pet_defaults(self._econ(tg))["name"] = name
        await self._save()
        return {"msg": f"✅ Кличка: {name}", "kind": "ok"}

    async def act_name(self, tg, b):
        name = re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", "", str(b.get("name", "")))).strip()[:24]
        if name and len(name) < 2:
            raise ApiError("Ник — минимум 2 символа.")
        self._econ(tg)["nickname"] = name
        await self._save()
        return {"msg": "✅ Ник обновлён." if name else "Ник сброшен.", "kind": "ok"}

    async def act_market_buy(self, tg, b):
        B, econ = self.B, self._econ(tg)
        offer = next((o for o in B._market_data()["offers"] if o["id"] == str(b.get("id", ""))), None)
        if not offer:
            raise ApiError("Предложение уже исчезло — рынок обновился.")
        items = econ.setdefault("items", [])
        if offer["item"] != "district_info" and offer["item"] in items:
            raise ApiError("У тебя это уже есть.")
        price = B._market_price(offer, econ)
        if econ["balance"] < price:
            raise ApiError("Не хватает напасов.")
        econ["balance"] -= price
        rep = max(-100, min(100, int(econ.get("reputation", 0)) + 2))
        econ["reputation"] = rep
        scam = max(0.01, min(0.35, float(offer.get("scam_chance", 0)) - rep * 0.0015))
        if random.random() < scam:
            econ["reputation"] = max(-100, rep - 8)
            res = {"msg": "🤡 Барыга кинул тебя: деньги ушли, товара нет.", "kind": "err"}
        elif offer["item"] == "district_info":
            econ["reputation"] = min(100, rep + 5)
            res = {"msg": "🗺 Инфа куплена, репутация растёт.", "kind": "ok"}
        else:
            items.append(offer["item"])
            res = {"msg": f"✅ Сделка прошла: {offer['title']}", "kind": "win"}
        await self._save()
        return res

    async def act_territory_capture(self, tg, b):
        ok, msg = self.B._territory_capture(self._user(tg), str(b.get("id", "")))
        if not ok:
            raise ApiError(plain(msg))
        await self._save()
        return {"msg": plain(msg), "kind": "win"}

    async def act_event_join(self, tg, b):
        # Cached clients may still have the old button; never accept new entries.
        raise ApiError("Старые уличные ивенты отключены.")

    # ---------- Privileges / Roles ----------
    async def act_buy_status(self, tg, b):
        B, econ = self.B, self._econ(tg)
        target = str(b.get("status") or "").lower()
        cur = str(econ.get("status") or "none")
        role = str(econ.get("role") or "user")
        if role in ("admin", "owner") or cur == "premium":
            return {"msg": "У тебя уже максимальный статус.", "kind": "ok", "status": cur, "role": role}
        if target == "vip":
            if cur == "vip":
                return {"msg": "VIP уже активен.", "kind": "ok", "status": cur}
            price = 200_000
            if econ["balance"] < price:
                raise ApiError(f"Нужно {price} напасов.")
            econ["balance"] -= price
            econ["status"] = "vip"
            await self._save()
            return {"msg": "👑 VIP активирован! x1.5 фарм, -25% кулдауны, +40% склад.", "kind": "win", "status": "vip", "balance": econ["balance"]}
        if target == "premium":
            if cur == "none":
                price = 1_000_000
            elif cur == "vip":
                price = 800_000
            else:
                return {"msg": "PREMIUM уже активен.", "kind": "ok", "status": cur}
            if econ["balance"] < price:
                raise ApiError(f"Нужно {price} напасов.")
            econ["balance"] -= price
            econ["status"] = "premium"
            await self._save()
            return {"msg": "💎 PREMIUM активирован! x2.5 фарм, -50% кулдауны, x2 склад.", "kind": "win", "status": "premium", "balance": econ["balance"]}
        raise ApiError("Неизвестный статус. Используй vip или premium.")

    async def act_set_title(self, tg, b):
        econ = self._econ(tg)
        role = str(econ.get("role") or "user")
        st = str(econ.get("status") or "none")
        if role not in ("admin", "owner") and st != "premium":
            raise ApiError("Кастомный титул доступен только PREMIUM и выше.")
        title = re.sub(r"[\x00-\x1f\x7f]", "", str(b.get("title", ""))).strip()[:20]
        econ["custom_title"] = title
        await self._save()
        return {"msg": "Титул сохранён." if title else "Титул сброшен.", "kind": "ok", "custom_title": title}

    async def act_admin_set_role(self, tg, b):
        B = self.B
        caller_id = int(tg["id"])
        if not B.is_admin(caller_id):
            raise ApiError("Только для администраторов.", status=403)
        target_id = int(b.get("user_id") or 0)
        if not target_id:
            raise ApiError("Укажи user_id.")
        action = str(b.get("action") or "").lower()
        te = B.get_user_economy(target_id)
        caller_role = str(B.get_user_economy(caller_id).get("role") or "user")
        is_owner_caller = B.is_owner(caller_id)

        if target_id == B.OWNER_TELEGRAM_ID or action == "grant_owner":
            raise ApiError("Роль OWNER закреплена за системным ID.",status=403)
        if action in ("grant_admin", "revoke_admin", "grant_owner"):
            if not is_owner_caller:
                raise ApiError("Только OWNER может выдавать/снимать ADMIN и OWNER.", status=403)
            if target_id == B.OWNER_TELEGRAM_ID and action in ("revoke_admin", "grant_admin"):
                # Cannot demote the true owner
                if action == "revoke_admin":
                    raise ApiError("Нельзя снять OWNER с главного аккаунта.", status=403)
            if action == "grant_admin":
                te["role"] = "admin"
                B.grant_admin(target_id)
                await self._save()
                try: await B.notify_user(target_id, "🛡️ Тебе выдана роль <b>ADMIN</b>.")
                except Exception: pass
                return {"msg": f"ADMIN выдан {target_id}.", "kind": "win"}
            if action == "revoke_admin":
                if te.get("role") == "owner" and target_id == B.OWNER_TELEGRAM_ID:
                    raise ApiError("Нельзя снять OWNER.", status=403)
                te["role"] = "user"
                g = B.get_global_data()
                if target_id in g.get("admins", []):
                    g["admins"] = [x for x in g["admins"] if x != target_id]
                await self._save()
                try: await B.notify_user(target_id, "Роль ADMIN снята.")
                except Exception: pass
                return {"msg": f"ADMIN снят с {target_id}.", "kind": "ok"}
        if action in ("grant_vip", "grant_premium", "revoke_status"):
            if action == "grant_vip":
                te["status"] = "vip"
                note = "⭐ Тебе выдан статус <b>VIP</b>!"
            elif action == "grant_premium":
                te["status"] = "premium"
                note = "💎 Тебе выдан статус <b>PREMIUM</b>!"
            else:
                te["status"] = "none"
                note = "Статус привилегий снят."
            await self._save()
            try:
                await self.B.notify_user(target_id, note)
            except Exception:
                pass
            return {"msg": f"Статус обновлён для {target_id}: {te['status']}.", "kind": "ok"}

        if action == "set_debuff":
            text = re.sub(r"[\x00-\x1f\x7f]", "", str(b.get("text", ""))).strip()[:40]
            te["temp_debuff"] = text
            await self._save()
            try:
                if text:
                    await B.notify_user(target_id, f"🤡 Админ повесил на тебя титул: <b>{_html.escape(text)}</b>")
                else:
                    await B.notify_user(target_id, "Титул-прикол снят.")
            except Exception:
                pass
            return {"msg": "Титул-прикол обновлён.", "kind": "ok"}

        if action == "add_balance":
            amount = int(b.get("amount") or 0)
            if abs(amount) > 10_000_000:
                raise ApiError("Слишком большая сумма.")
            te["balance"] = int(te.get("balance", 0)) + amount
            await self._save()
            try:
                sign = '+' if amount >= 0 else ''
                await self.B.notify_user(target_id, f'💰 Админ изменил твой баланс: <b>{sign}{amount}</b> напасов.\nСейчас: <b>{te["balance"]}</b> 🚬')
            except Exception:
                pass
            return {"msg": f"Баланс {target_id}: {te['balance']}.", "kind": "ok", "balance": te["balance"]}

        if action == "toggle_god":
            if not is_owner_caller and caller_role != "admin":
                raise ApiError("Нет доступа.")
            # Only for self or owner can toggle for others? Task: toggle for self mainly
            me = B.get_user_economy(caller_id)
            me["god_mode"] = not bool(me.get("god_mode"))
            await self._save()
            return {"msg": f"God Mode {'ВКЛ' if me['god_mode'] else 'ВЫКЛ'}.", "kind": "ok", "god_mode": me["god_mode"]}

        raise ApiError("Неизвестное действие.")

    async def act_admin_announce(self, tg, b):
        if not self.B.is_admin(int(tg["id"])):
            raise ApiError("Только для админов.", status=403)
        text = str(b.get("text") or "").strip()[:500]
        if not text:
            raise ApiError("Пустой анонс.")
        g = self.B.get_global_data()
        g["global_announce"] = {"text": text, "ts": time.time(), "by": int(tg["id"])}
        await self._save()
        return {"msg": "Анонс отправлен.", "kind": "ok"}

    async def act_admin_gold_rain(self, tg, b):
        if not self.B.is_admin(int(tg["id"])):
            raise ApiError("Только для админов.", status=403)
        amount = max(100, min(100_000, int(b.get("amount") or 1000)))
        g = self.B.get_global_data()
        g["gold_rain"] = {"amount": amount, "ts": time.time(), "claimed": {}, "by": int(tg["id"])}
        await self._save()
        return {"msg": f"Золотой дождь: {amount} напасов. Игроки могут забрать.", "kind": "win"}

    async def act_claim_rain(self, tg, _):
        g = self.B.get_global_data()
        rain = g.get("gold_rain")
        if not rain or time.time() - float(rain.get("ts", 0)) > 3600:
            raise ApiError("Дождь уже закончился.")
        uid = str(tg["id"])
        if uid in rain.get("claimed", {}):
            raise ApiError("Ты уже забрал.")
        amount = int(rain.get("amount", 0))
        econ = self._econ(tg)
        econ["balance"] = int(econ.get("balance", 0)) + amount
        rain.setdefault("claimed", {})[uid] = time.time()
        await self._save()
        return {"msg": f"Забрал {amount} напасов из золотого дождя!", "kind": "win", "balance": econ["balance"]}

    async def act_passive_income(self, tg, _):
        """PREMIUM+ hourly passive napas. Call from client or on snapshot."""
        B, econ = self.B, self._econ(tg)
        priv = B.privilege_multipliers(econ)
        if not priv.get("passive_hourly"):
            raise ApiError("Пассивный доход только для PREMIUM и выше.")
        now = time.time()
        last = float(econ.get("passive_ts", 0) or 0)
        hours = int((now - last) // 3600) if last else 1
        if hours < 1:
            left = int(3600 - (now - last))
            raise ApiError(f"Следующий пассив через {left // 60} мин.")
        hours = min(hours, 24)  # cap backlog
        # ~0.3–0.8% of balance per hour, min 150, max 8000
        rate = random.uniform(0.003, 0.008)
        per = max(150, min(8000, int(max(0, econ["balance"]) * rate)))
        total = per * hours
        econ["balance"] = int(econ.get("balance", 0)) + total
        econ["passive_ts"] = now
        await self._save()
        return {"msg": f"💎 Пассив: +{total} напасов за {hours} ч.", "kind": "win", "balance": econ["balance"]}

    async def act_racketeer(self, tg, _):
        """PREMIUM 'Щипануть' — take 1% (cap 5000) from random statusless player, once per 12h."""
        B, econ = self.B, self._econ(tg)
        priv = B.privilege_multipliers(econ)
        if not priv.get("racketeer"):
            raise ApiError("Щипануть доступно только PREMIUM и выше.")
        now = time.time()
        last = float(econ.get("racket_ts", 0) or 0)
        if now - last < 12 * 3600:
            left = int(12 * 3600 - (now - last))
            raise ApiError(f"Щипануть через {left // 3600} ч {left % 3600 // 60} мин.")
        # pick random victim without status/role
        candidates = []
        for uid, e in B.get_global_data()["economy"].items():
            if not isinstance(e, dict) or not str(uid).isdigit():
                continue
            if int(uid) == int(tg["id"]):
                continue
            st = str(e.get("status") or "none")
            role = str(e.get("role") or "user")
            if st == "none" and role == "user" and int(e.get("balance", 0)) >= 100:
                candidates.append((int(uid), e))
        if not candidates:
            raise ApiError("Некого щипануть — все под крышей.")
        victim_id, victim = random.choice(candidates)
        take = min(5000, max(1, int(victim["balance"] * 0.01)))
        victim["balance"] = int(victim["balance"]) - take
        econ["balance"] = int(econ.get("balance", 0)) + take
        econ["racket_ts"] = now
        aname = B.get_player_name(self._user(tg))
        try:
            from kumar_fun import news
            vname = B.resolve_user_display_name(str(victim_id))
            news(B, f"🤡 {aname} щипанул {vname} на {take} напасов.")
        except Exception:
            pass
        await self._save()
        try:
            await B.notify_user(victim_id, f"🤡 <b>{_html.escape(aname)}</b> щипанул тебя на <b>{take}</b> напасов.")
        except Exception:
            pass
        return {"msg": f"🤡 Щипанул игрока {victim_id}: +{take} напасов.", "kind": "win", "balance": econ["balance"]}






    # ----- плеер района (kumar_music): файлы на диске, в памяти бота только метаданные -----
    def _music_dir(self):
        try:
            return MU.music_dir(os.path.dirname(os.path.abspath(__file__)))
        except MU.MusicError as e:
            raise ApiError(str(e), 500) from e

    def _music_payload(self, uid, **extra):
        store = MU.store_of(self.B.get_global_data())
        tracks = MU.public_list(store, self._music_dir())
        return {"ok": True, "tracks": tracks, "is_admin": bool(self.B.is_admin(int(uid))),
                "limits": {"max_mb": MU.MAX_BYTES // (1024 * 1024), "daily": MU.USER_DAILY_LIMIT}, **extra}

    async def get_music(self, tg, _):
        return self._music_payload(tg["id"])

    async def act_music(self, tg, body):
        """Список и удаление. Загрузка идёт отдельным потоковым запросом /music_upload."""
        uid = int(tg["id"])
        action = str(body.get("action") or "list")
        if action == "list":
            return self._music_payload(uid)
        if action == "delete":
            if not self.B.is_admin(uid):
                raise ApiError("Удалять треки могут только админы.", 403)
            try:
                t = MU.delete_track(MU.store_of(self.B.get_global_data()), self._music_dir(), body.get("id"))
            except MU.MusicError as e:
                raise ApiError(str(e)) from e
            await self._save()
            return self._music_payload(uid, msg=f"Трек «{t.get('title') or ''}» удалён.", kind="win")
        raise ApiError("Неизвестное действие.")

    async def music_receive(self, tg, title, declared_len, chunks):
        """Принимает трек потоком. chunks — async-итератор байтов. Возвращает ответ для клиента.

        Файл пишется во временный файл, проверяется по первым байтам и размеру, и только потом
        получает постоянное имя. Любая ошибка убирает временный файл.
        """
        uid = int(tg["id"])
        store = MU.store_of(self.B.get_global_data())
        directory = self._music_dir()
        is_admin = bool(self.B.is_admin(uid))
        try:
            MU.check_can_upload(store, uid, is_admin)
            if declared_len is not None and declared_len > MU.MAX_BYTES:
                raise MU.MusicError(f"Файл больше {MU.MAX_BYTES // (1024 * 1024)} МБ.")
        except MU.MusicError as e:
            raise ApiError(str(e), 413 if "больше" in str(e) else 400) from e
        tmp = os.path.join(directory, f"_tmp_{uuid.uuid4().hex}")
        size, head, kind = 0, b"", None
        try:
            with open(tmp, "wb") as f:
                async for chunk in chunks:
                    if not chunk:
                        continue
                    if len(head) < 16:
                        head += chunk[:16 - len(head)]
                        if len(head) >= 12:
                            kind = MU.sniff(head)
                            if kind is None:
                                raise MU.MusicError("Это не аудиофайл. Нужен MP3, M4A, OGG, WAV, AAC или FLAC.")
                    size += len(chunk)
                    if size > MU.MAX_BYTES:
                        raise MU.MusicError(f"Файл больше {MU.MAX_BYTES // (1024 * 1024)} МБ.")
                    f.write(chunk)
            kind = kind or MU.sniff(head)
            if size < 1024 or kind is None:
                raise MU.MusicError("Файл пустой или это не аудио. Нужен MP3, M4A, OGG, WAV, AAC или FLAC.")
            if MU.total_bytes(store) + size > MU.MAX_TOTAL_BYTES:
                raise MU.MusicError("Место под треки закончилось. Пусть админ удалит ненужные.")
            ext, mime = kind
            fname = f"{uuid.uuid4().hex[:16]}{ext}"
            os.replace(tmp, os.path.join(directory, fname))
        except MU.MusicError as e:
            self._music_unlink(tmp)
            raise ApiError(str(e), 413 if "больше" in str(e) else 400) from e
        except Exception:
            self._music_unlink(tmp)
            raise
        name = _html.unescape(self.B.get_player_name(self._user(tg))) if hasattr(self.B, "get_player_name") else str(uid)
        track = MU.add_track(store, uid=uid, author=name, title=MU.clean_title(title, "Без названия"),
                             file=fname, mime=mime, size=size)
        await self._save()
        return self._music_payload(uid, msg=f"Трек «{track['title']}» загружен.", kind="win", added=track["id"])

    @staticmethod
    def _music_unlink(path):
        try:
            os.remove(path)
        except OSError:
            pass

    async def get_notifications(self, tg, _):
        from kumar_notify import list_inbox
        return list_inbox(self.B, int(tg["id"]), limit=40)

    async def act_notifications(self, tg, body):
        from kumar_notify import mark_read, clear_inbox, set_prefs, list_inbox
        uid = int(tg["id"])
        action = str(body.get("action") or "list").lower()
        if action == "read":
            ids = body.get("ids") if isinstance(body.get("ids"), list) else None
            n = mark_read(self.B, uid, str(body.get("id") or "") or None, all_items=False, ids=ids)
            await self._save()
            return {"msg": f"Прочитано: {n}", "kind": "ok", **list_inbox(self.B, uid, limit=40)}
        if action in ("read_all", "readall"):
            n = mark_read(self.B, uid, all_items=True)
            await self._save()
            return {"msg": f"Прочитано: {n}", "kind": "ok", **list_inbox(self.B, uid, limit=40)}
        if action == "clear":
            n = clear_inbox(self.B, uid, read_only=bool(body.get("read_only")))
            await self._save()
            return {"msg": f"Удалено: {n}", "kind": "ok", **list_inbox(self.B, uid, limit=40)}
        if action == "prefs":
            prefs = set_prefs(self.B, uid, body)
            await self._save()
            return {"msg": "Настройки уведомлений сохранены.", "kind": "ok", "prefs": prefs, **list_inbox(self.B, uid, limit=40)}
        return list_inbox(self.B, uid, limit=40)

    async def get_admin_social(self, tg, body_or_none):
        """Social admin: overview / reports / blocks / communities / modlog."""
        from kumar_admin_hub import (
            social_overview, social_reports, social_blocks,
            social_communities_admin, social_moderation_log, AdminError,
        )
        body = body_or_none if isinstance(body_or_none, dict) else {}
        section = str(body.get("section") or "overview")
        uid = int(tg["id"])
        try:
            if section == "reports":
                return social_reports(self.B, uid, limit=int(body.get("limit") or 50))
            if section == "blocks":
                return social_blocks(self.B, uid, limit=int(body.get("limit") or 50))
            if section == "communities":
                return social_communities_admin(self.B, uid, limit=int(body.get("limit") or 40))
            if section == "bans":
                from kumar_admin_hub import social_bans
                return social_bans(self.B, uid, limit=int(body.get("limit") or 50))
            if section == "modlog":
                return social_moderation_log(self.B, uid, limit=int(body.get("limit") or 50))
            return social_overview(self.B, uid)
        except AdminError as e:
            raise ApiError(str(e), getattr(e, "status", 400)) from e

    async def act_admin_social(self, tg, body):
        from kumar_admin_hub import (
            social_resolve_report, social_force_delete_community, AdminError,
        )
        uid = int(tg["id"])
        action = str(body.get("action") or "").lower()
        try:
            if action == "resolve_report":
                result = social_resolve_report(
                    self.B, uid,
                    str(body.get("report_id") or body.get("report") or ""),
                    str(body.get("decision") or ""),
                    str(body.get("reason") or ""),
                )
            elif action == "ban_user":
                from kumar_admin_hub import social_ban_user
                result = social_ban_user(self.B, uid, int(body.get("target") or 0), float(body.get("hours") or 0), str(body.get("reason") or ""))
            elif action == "unban_user":
                from kumar_admin_hub import social_unban_user
                result = social_unban_user(self.B, uid, int(body.get("target") or 0), str(body.get("reason") or ""))
            elif action == "set_moderator":
                from kumar_admin_hub import social_set_moderator
                result = social_set_moderator(self.B, uid, int(body.get("target") or 0), bool(body.get("enabled", True)), str(body.get("reason") or ""))
            elif action == "hide_post":
                from kumar_admin_hub import social_hide_post
                result = social_hide_post(self.B, uid, str(body.get("post_id") or ""), bool(body.get("hidden", True)), str(body.get("reason") or ""))
            elif action == "delete_community":
                result = social_force_delete_community(
                    self.B, uid,
                    str(body.get("id") or body.get("community_id") or ""),
                    str(body.get("reason") or ""),
                )
            else:
                raise ApiError("Неизвестное действие admin_social.")
        except AdminError as e:
            raise ApiError(str(e), getattr(e, "status", 400)) from e
        except (ValueError, TypeError) as e:
            raise ApiError("Некорректные параметры.") from e
        await self._save()
        return result

    async def get_admin_hub(self, tg, _):
        """Единая админ-панель: обзор + финансы + audit + anomalies."""
        from kumar_admin_hub import overview, finance, audit_feed, suspicious, AdminError
        try:
            actor = int(tg["id"])
            ov = overview(self.B, actor)
            fin = finance(self.B, actor)
            log = audit_feed(self.B, actor, limit=25)
            sus = suspicious(self.B, actor)
        except AdminError as e:
            raise ApiError(str(e), getattr(e, "status", 403)) from e
        return {"overview": ov, "finance": fin, "audit": log, "suspicious": sus, "ok": True}

    async def act_admin_hub(self, tg, body):
        """Единые админ-действия. action: search|player|role|resources|block|donate|debuff|god|audit."""
        from kumar_admin_hub import (
            find_players, player_detail, grant_role, grant_resources,
            set_block, grant_donate, set_debuff, toggle_god, audit_feed,
            player_history, suspicious, AdminError,
        )
        actor = int(tg["id"])
        action = str(body.get("action") or "").lower()
        try:
            if action in ("search", "players"):
                return find_players(self.B, actor, q=str(body.get("q") or ""), page=int(body.get("page") or 0), limit=int(body.get("limit") or 20))
            if action == "player":
                return player_detail(self.B, actor, int(body.get("user_id") or body.get("target") or 0))
            if action in ("grant_admin", "revoke_admin", "grant_vip", "grant_premium", "revoke_status"):
                r = grant_role(self.B, actor, int(body.get("user_id") or body.get("target") or 0), action)
                await self._save()
                return r
            if action == "resources":
                r = grant_resources(
                    self.B, actor, int(body.get("user_id") or body.get("target") or 0),
                    balance_delta=int(body.get("balance") or body.get("amount") or 0),
                    authority_delta=int(body.get("authority") or 0),
                    reason=str(body.get("reason") or ""),
                )
                await self._save()
                return r
            if action in ("block", "unblock"):
                r = set_block(self.B, actor, int(body.get("user_id") or body.get("target") or 0), action == "block", str(body.get("reason") or ""))
                await self._save()
                return r
            if action == "donate":
                r = grant_donate(self.B, actor, int(body.get("user_id") or body.get("target") or 0), str(body.get("product") or ""))
                await self._save()
                return r
            if action == "debuff":
                r = set_debuff(self.B, actor, int(body.get("user_id") or body.get("target") or 0), str(body.get("text") or ""))
                await self._save()
                return r
            if action == "god":
                r = toggle_god(self.B, actor)
                await self._save()
                return r
            if action == "audit":
                tid = body.get("user_id") or body.get("target")
                aid = body.get("actor_id") or body.get("actor")
                return audit_feed(
                    self.B, actor,
                    limit=int(body.get("limit") or 30),
                    target_id=int(tid) if tid else None,
                    actor_filter=int(aid) if aid else None,
                    action_prefix=str(body.get("action_prefix") or body.get("prefix") or ""),
                )
            if action in ("history", "player_history"):
                return player_history(self.B, actor, int(body.get("user_id") or body.get("target") or 0), limit=int(body.get("limit") or 40))
            if action == "suspicious":
                return suspicious(self.B, actor)
            raise AdminError("Неизвестное действие admin_hub.")
        except AdminError as e:
            raise ApiError(str(e), getattr(e, "status", 400)) from e

    async def get_admin_players(self, tg, body):
        """Paginated player directory for admin panel. Query: q, page (0-based), limit."""
        if not self.B.is_admin(int(tg['id'])):
            raise ApiError('Только для администраторов.', status=403)
        body = body or {}
        q = str(body.get('q') or '').strip().lower()
        page = max(0, int(body.get('page') or 0))
        limit = min(50, max(5, int(body.get('limit') or 20)))
        rows = []
        for uid, e in self.B.get_global_data().get('economy', {}).items():
            if not isinstance(e, dict) or not str(uid).isdigit():
                continue
            nick = str(e.get('nickname') or e.get('name') or '')
            if q:
                if q not in nick.lower() and q not in str(uid):
                    continue
            rows.append({
                'id': int(uid),
                'name': nick or f'#{uid}',
                'balance': int(e.get('balance', 0)),
                'authority': int(e.get('authority', 0)),
                'status': str(e.get('status') or 'none'),
                'role': str(e.get('role') or 'user'),
                'custom_title': str(e.get('custom_title') or '')[:20], 'limited_title': NY.limited_title(e),
            })
        rows.sort(key=lambda r: (-r['authority'], -r['balance'], r['id']))
        total = len(rows)
        start = page * limit
        chunk = rows[start:start + limit]
        return {
            'players': chunk,
            'page': page,
            'limit': limit,
            'total': total,
            'has_next': start + limit < total,
        }

    async def act_admin_players(self, tg, body):
        # POST with search body — same as GET logic
        return await self.get_admin_players(tg, body)


    async def act_clan_treasury(self, tg, body):
        uid = int(tg["id"])
        action = str(body.get("action") or "deposit")
        amount = _int(body.get("amount"), 50)
        if action == "deposit":
            ok, msg = self.B.clan_deposit(uid, amount)
        elif action == "withdraw":
            ok, msg = self.B.clan_withdraw(uid, amount)
        elif action == "set_role":
            ok, msg = self.B.clan_set_role(uid, _int(body.get("target"), 1), str(body.get("role") or "member"))
        else:
            raise ApiError("Неизвестное действие казны.")
        if not ok:
            raise ApiError(msg)
        await self._save()
        return {"msg": msg, "kind": "ok"}

    async def act_car_tune(self, tg, body):
        """Garage: light tune — +profit or +chance for active car, costs napas."""
        from kumar_tx import debit, TxError
        econ = self._econ(tg)
        car_id = str(body.get("car_id") or econ.get("active_car") or "")
        kind = str(body.get("kind") or "profit")  # profit | chance | paint
        cars = list(econ.get("cars") or [])
        car = next((c for c in cars if c.get("id") == car_id), None)
        if not car and car_id in ("bmw_e39", "boomer"):
            raise ApiError("Магазинные тачки тюнингуются через Сани (контакты).")
        if not car:
            raise ApiError("Выбери свою тачку из гаража.")
        levels = car.setdefault("tune", {"profit": 0, "chance": 0})
        if kind == "paint":
            color = re.sub(r"[^\w\s#]", "", str(body.get("color") or ""))[:20]
            cost = 2500
            try:
                debit(econ, cost, reason="Покраска авто", now=self.B.now_local().timestamp())
            except TxError as e:
                raise ApiError(str(e)) from e
            car["paint"] = color or "custom"
            await self._save()
            return {"msg": f"🎨 Покраска «{car['paint']}» нанесена (−{cost}).", "kind": "win"}
        if kind not in ("profit", "chance"):
            raise ApiError("Тюнинг: profit, chance или paint.")
        lvl = int(levels.get(kind, 0))
        if lvl >= 5:
            raise ApiError("Максимум 5 уровней тюнинга.")
        cost = 5000 + lvl * 4000
        try:
            debit(econ, cost, reason=f"Тюнинг {kind}", now=self.B.now_local().timestamp())
        except TxError as e:
            raise ApiError(str(e)) from e
        levels[kind] = lvl + 1
        if kind == "profit":
            car["profit"] = int(car.get("profit", 0)) + 3
        else:
            car["chance"] = int(car.get("chance", 0)) + 1
        await self._save()
        return {"msg": f"🔧 Тюнинг {kind} ур.{levels[kind]} (−{cost}).", "kind": "win", "car": car}


class RateLimiter:
    CLEANUP_INTERVAL = 60.0
    MAX_KEYS = 100_000

    def __init__(self, limit=30, window=10.0):
        self.limit, self.window, self.hits = limit, window, defaultdict(deque)
        self._last_cleanup = 0.0

    def _cleanup(self, now: float, force: bool = False) -> None:
        if not force and now - self._last_cleanup < self.CLEANUP_INTERVAL:
            return
        self._last_cleanup = now
        cutoff = now - self.window
        for key, q in list(self.hits.items()):
            while q and q[0] <= cutoff:
                q.popleft()
            if not q:
                self.hits.pop(key, None)

    def allow(self, key) -> bool:
        now = time.monotonic()
        self._cleanup(now)
        if key not in self.hits and len(self.hits) >= self.MAX_KEYS:
            self._cleanup(now, force=True)
            if len(self.hits) >= self.MAX_KEYS:
                return False
        q = self.hits[key]
        while q and now - q[0] > self.window:
            q.popleft()
        if not q:
            self.hits.pop(key, None)
            q = self.hits[key]
        if len(q) >= self.limit:
            return False
        q.append(now)
        return True


async def dispatch(api, limiter, method: str, name: str, auth_header: str, body):
    """Ядро обработки запроса: возвращает (http_status, dict)."""
    B, is_get = api.B, method == "GET"
    name = name.replace("/", "_")
    # Чтение с параметрами: GET не передаёт тело, поэтому мини-апп шлёт POST с {"_view": true}.
    # Такой запрос идёт в get_<name> (только чтение, без сохранения), а не в act_<name>.
    is_view = (not is_get) and isinstance(body, dict) and body.get("_view") is True
    fn = None if name.startswith("_") else getattr(api, ("get_" if (is_get or is_view) else "act_") + name, None)
    if not fn:
        return 404, {"ok": False, "msg": "Нет такого метода"}
    tg = validate_init_data(auth_header[4:] if auth_header.lower().startswith("tma ") else "", B.BOT_TOKEN)
    if not tg:
        return 401, {"ok": False, "msg": "Открой мини-апп из Telegram"}
    if name in ("world", "admin_world") and not api.world_enabled:
        return 410, {"ok": False, "msg": "Kumar World закрыт. Данные сохранены; открой Район или Штаб дня."}
    is_sync = isinstance(body, dict) and body.get("action") == "sync" and name in ("wh_room", "lg_room")
    bucket = getattr(limiter, "sync", None) if is_sync else None
    if not (bucket or limiter).allow(tg["id"]):
        if name in ("newyear_preview", "ultra_agent_qa"):
            return 429, {"ok": False, "msg": "Не так быстро, братан."}
        try:
            from kumar_os_audit import audit
            from kumar_os_roles import resolve_os_role
            rate_econ=B.get_user_economy(int(tg["id"]))
            audit(B,actor_id=int(tg["id"]),actor_role=resolve_os_role(int(tg["id"]),rate_econ,B),action="api_rate_limited",target_id=int(tg["id"]),result="throttled")
        except Exception: pass
        return 429, {"ok": False, "msg": "Не так быстро, братан."}
    http_status = 200
    try:
        if not isinstance(body, dict):
            raise ApiError("Неверный запрос.")
        if name in ("newyear_preview", "ultra_agent_qa"):
            return 200, {**await fn(tg, body), "ok": True}
        if NY.active(time.time()) and NY.award_user(B, tg["id"], str(tg.get("first_name") or "")):
            await B.save_memory_to_storage(force=True, reason="Новогодний подарок")
        if name in ("ultra_agent", "live_city"):
            return 200, {**await fn(tg, body), "ok": True}
        if name == "os":
            result = await fn(tg, body)
            if not is_get:
                await api._save()
            return 200, {**result, "ok": True}
        _now = time.time()
        if _now - _ACCRUE["ts"] >= ACCRUE_EVERY:
            _ACCRUE["ts"] = _now
            if B.accrue_kebab_shops():
                await api._save()
        res = await fn(tg, body)
        if not is_get and not is_view and getattr(B, "_tg_outbox", None):
            # Социальные уведомления уходят в ЛС бота фоном, не задерживая ответ
            from kumar_notify import flush_tg
            asyncio.create_task(flush_tg(B))
        is_warehouse_move = (not is_get and name in ('warehouse', 'wh_room', 'lg_room') and isinstance(body, dict) and body.get('action') in ('move', 'sync'))
        if not is_warehouse_move and not is_get and not is_view:
            # Sync ONLY the acting player — full-economy walk was O(n) on every click
            try:
                econ = B.get_user_economy(int(tg['id']))
                sync(econ, B.TITLE_THRESHOLDS, B.now_local().timestamp(), name or 'Игровая операция')
            except Exception:
                pass
            await api._save()
        if is_get and name=='me':res={'me':api.snapshot(tg)}
        res.setdefault("ok", True)
    except ApiError as e:
        res = {"ok": False, "msg": str(e)}
        return getattr(e, "status", 400), res
    except Exception as e:  # не роняем бота из-за мини-аппа
        print(f"[webapp] {name}: {e!r}")
        res = {"ok": False, "msg": "Ошибка сервера, попробуй ещё раз."}
        http_status = 500
    if not is_get and not (name in ('warehouse', 'wh_room', 'lg_room') and isinstance(body, dict) and body.get('action') in ('move', 'sync')):
        try:
            res["me"] = api.snapshot(tg)
        except Exception as e:
            print(f"[webapp] snapshot: {e!r}")
    return http_status, res


def register(app, B, *, world_enabled=False):
    """Подключает страницу /app и API /api/* к существующему aiohttp-приложению."""
    from aiohttp import web

    api, limiter = KumarWebApi(B, world_enabled=world_enabled), RateLimiter()
    limiter.sync = RateLimiter(limit=60, window=10.0)  # синхронизация смены: ~4 запроса/с
    upload_limiter = RateLimiter(limit=4, window=60.0)  # загрузка треков: не больше 4 в минуту на игрока

    def reply(data, status=200):
        return web.json_response(data, status=status, dumps=lambda o: json.dumps(o, ensure_ascii=False))

    # Статику читаем с диска только при изменении файла, отдаём со сжатием и ETag:
    # повторные открытия мини-аппа не гоняют 350 КБ по сети и не грузят процесс.
    _static = {}

    def static_file(request, path, content_type, cache_control, missing_text):
        try:
            st = os.stat(path)
        except OSError:
            return web.Response(status=404 if content_type != "text/html" else 500, text=missing_text)
        entry = _static.get(path)
        if entry is None or entry["mtime"] != st.st_mtime_ns or entry["size"] != st.st_size:
            with open(path, "rb") as f:
                body = f.read()
            entry = {"mtime": st.st_mtime_ns, "size": st.st_size, "body": body,
                     "gz": None if content_type == "image/png" else gzip.compress(body, 6),
                     "etag": '"' + hashlib.sha1(body).hexdigest()[:20] + '"'}
            _static[path] = entry
        headers = {"Cache-Control": cache_control, "ETag": entry["etag"], "Vary": "Accept-Encoding"}
        if request.headers.get("If-None-Match") == entry["etag"]:
            return web.Response(status=304, headers=headers)
        use_gz = entry["gz"] is not None and "gzip" in request.headers.get("Accept-Encoding", "")
        if use_gz:
            headers["Content-Encoding"] = "gzip"
        return web.Response(body=entry["gz"] if use_gz else entry["body"], content_type=content_type,
                            charset="utf-8" if content_type != "image/png" else None, headers=headers)

    here = os.path.dirname(os.path.abspath(__file__))

    async def index(request):
        # no-cache: браузер каждый раз спрашивает «не изменилось?» и получает 304 без тела
        return static_file(request, HTML_PATH, "text/html", "no-cache", "kumar_app.html не найден рядом с bot.py")

    async def latest_apk(request):
        """Redirects directly to the newest published, non-draft signed APK asset."""
        try:
            from jarviss_updates import _latest_build
            build, apk, _page = await _latest_build()
        except Exception as exc:
            print(f"[Jarviss APK] release lookup failed: {type(exc).__name__}")
            return web.Response(status=503, text="APK update is temporarily unavailable")
        if not build or not apk.startswith("https://"):
            return web.Response(status=404, text="No signed APK release is available yet")
        return web.HTTPFound(apk)

    async def launcher_photo(request):
        return static_file(request, os.path.join(here, "kumar_launcher_hero.png"), "image/png",
                           "public, max-age=86400", "launcher image not found")

    async def warehouse_js(request):
        return static_file(request, os.path.join(here, "kumar_warehouse.js"), "application/javascript",
                           "no-cache", "warehouse scene not found")

    async def live_city_js(request):
        return static_file(request, os.path.join(here, "kumar_live_city.js"), "application/javascript",
                           "no-cache", "live city not found")

    async def city_map_js(request):
        return static_file(request, os.path.join(here, "kumar_city_map.js"), "application/javascript",
                           "no-cache", "city map not found")

    async def handle(request):
        body = {}
        if request.method != "GET":
            try:
                body = await request.json()
            except Exception:
                body = None
        status, data = await dispatch(api, limiter, request.method, request.match_info["name"],
                                      request.headers.get("Authorization", ""), body)
        response = reply(data, status)
        if request.match_info["name"] in ("ultra_agent", "newyear_preview", "ultra_agent_qa", "live", "live_city"):
            response.headers["Cache-Control"] = "private, no-store"
        return response


    async def music_file(request):
        """Отдаёт трек. FileResponse сам поддерживает Range (перемотка, iPhone) и не грузит файл в память."""
        tid = str(request.match_info.get("tid") or "").strip()
        meta = MU.find_track(MU.store_of(api.B.get_global_data()), tid) if tid.isalnum() else None
        if not meta:
            return web.Response(status=404, text="track not found")
        fpath = os.path.join(api._music_dir(), os.path.basename(str(meta.get("file") or "")))
        if not os.path.isfile(fpath):
            return web.Response(status=404, text="file missing")
        return web.FileResponse(fpath, headers={
            "Content-Type": str(meta.get("mime") or "audio/mpeg"),
            "Cache-Control": "public, max-age=86400, immutable",
            "Accept-Ranges": "bytes",
        })

    async def music_upload(request):
        """POST /music_upload: тело запроса = сам аудиофайл, название в заголовке X-Title (URL-кодировка).

        Не base64 и не JSON: лимит aiohttp на тело (1 МБ) тут не действует, память не раздувается.
        """
        init = request.headers.get("Authorization", "")
        tg = validate_init_data(init[4:] if init.lower().startswith("tma ") else "", api.B.BOT_TOKEN)
        if not tg:
            return reply({"ok": False, "msg": "Открой мини-апп из Telegram"}, 401)
        if not upload_limiter.allow(tg["id"]):
            return reply({"ok": False, "msg": "Не так быстро, братан."}, 429)
        try:
            from urllib.parse import unquote
            title = unquote(request.headers.get("X-Title", ""))[:200]
            res = await api.music_receive(tg, title, request.content_length, request.content.iter_chunked(65536))
            return reply(res)
        except ApiError as e:
            return reply({"ok": False, "msg": str(e)}, getattr(e, "status", 400))
        except Exception as e:
            print(f"[music] upload: {e!r}")
            return reply({"ok": False, "msg": "Ошибка сервера при загрузке, попробуй ещё раз."}, 500)

    # ---- Kumar World realtime: WebSocket на существующем aiohttp-сервере ----
    rt_world = KWP.World(obstacles=KWP.city_obstacles(E_CATALOG)) if world_enabled else None

    def _rt_primary():
        st = getattr(api.B, "STORAGE", None)
        return getattr(st, "primary", None)

    async def _rt_persist(uid, x, y, zone):
        # точечная запись одной строки kumar_kv; полное сохранение состояния здесь НЕ вызывается
        return await KWS.save_position(_rt_primary(), uid, x, y, zone)

    def _rt_zone(uid, zone):
        KW.set_place(api.B.get_global_data(), uid, zone)

    async def _rt_authorize_room(visitor_uid, owner_uid):
        # Каждое WS-вступление повторно проверяет владение дома и приватность на сервере.
        try:
            root_now = api.B.get_global_data()
            _E_now, st_now, _now_now = api._evo()
            KWH.visit_home(root_now, st_now, int(visitor_uid), int(owner_uid))
            return True
        except Exception:
            return False

    async def _rt_room_layout(owner_uid):
        # Загружаем сохранённую расстановку для серверной проверки столкновений.
        root_now = api.B.get_global_data()
        _E_now, st_now, _now_now = api._evo()
        visit = KWH.visit_home(root_now, st_now, int(owner_uid), int(owner_uid))
        return visit.get("room", {})

    async def _rt_authorize_public_room(visitor_uid, place):
        # Публичное помещение доступно только у открытого здания и только рядом с его входом.
        if place not in rt_world.places or not KWI.is_public_interior(place):
            return False
        x, y = rt_world.places[place]
        return rt_world.can_interact(int(visitor_uid), x, y)

    async def _rt_public_room_layout(place):
        return KWI.get_public_interior(place)

    rt_hub = RT.Hub(rt_world, _rt_persist, on_zone=_rt_zone,
                    authorize_room=_rt_authorize_room, room_layout=_rt_room_layout,
                    authorize_public_room=_rt_authorize_public_room,
                    public_room_layout=_rt_public_room_layout) if world_enabled else None
    rt_flush = {"task": None}
    # Short-lived, one-use WebSocket tickets keep reusable Telegram initData out of URLs/logs.
    ws_tickets: dict[str, tuple[int, float]] = {}
    ws_ticket_limiter = RateLimiter(limit=20, window=60.0)

    def _same_origin(request):
        origin = request.headers.get("Origin", "")
        if not origin:
            return False
        try:
            parsed = urlsplit(origin)
            return parsed.scheme in ("https", "http") and parsed.netloc.lower() == request.host.lower()
        except Exception:
            return False

    async def ws_ticket_handler(request):
        if not _same_origin(request):
            return reply({"ok": False, "msg": "Недопустимый источник запроса."}, 403)
        auth = request.headers.get("Authorization", "")
        init = auth[4:] if auth.lower().startswith("tma ") else ""
        tg = validate_init_data(init, api.B.BOT_TOKEN)
        if not tg:
            return reply({"ok": False, "msg": "Открой мини-апп из Telegram."}, 401)
        if not world_enabled:
            return reply({"ok": False, "msg": "Kumar World закрыт."}, 410)
        uid = int(tg["id"])
        if not ws_ticket_limiter.allow(uid):
            return reply({"ok": False, "msg": "Слишком много подключений."}, 429)
        now_mono = time.monotonic()
        for old_ticket, (_, expires) in list(ws_tickets.items()):
            if expires <= now_mono:
                ws_tickets.pop(old_ticket, None)
        ticket = secrets.token_urlsafe(32)
        ws_tickets[ticket] = (uid, now_mono + 30.0)
        return reply({"ok": True, "ticket": ticket, "expires_in": 30})

    async def _rt_flush_loop():
        while True:
            await asyncio.sleep(RT.SAVE_INTERVAL)
            try:
                await rt_hub.flush(time.monotonic())
            except Exception as e:
                print(f"[world] flush: {e!r}")

    async def ws_handler(request):
        from aiohttp import WSMsgType
        if not world_enabled:
            return web.Response(status=410, text="Kumar World закрыт.")
        if not _same_origin(request):
            return web.Response(status=403, text="Недопустимый источник запроса")
        ticket = request.query.get("ticket", "")
        ticket_data = ws_tickets.pop(ticket, None) if ticket else None
        if ticket_data is None or ticket_data[1] <= time.monotonic():
            return web.Response(status=401, text="Сессия WebSocket истекла. Переподключись.")
        uid = int(ticket_data[0])                # uid выдан только после проверки подписанного initData
        ws = web.WebSocketResponse(heartbeat=20.0, max_msg_size=RT.MAX_MSG_BYTES)
        await ws.prepare(request)
        root = api.B.get_global_data()
        _E, st, _now = api._evo()
        places = api._world_places(st)
        KW.ensure_char(root, uid, places, time.time())
        if rt_flush["task"] is None or rt_flush["task"].done():
            rt_flush["task"] = asyncio.ensure_future(_rt_flush_loop())
        # Позиция: сначала точечное хранилище, затем legacy pos. Для нового персонажа
        # используем координаты его стартового здания (DEFAULT_PLACE), а не случайный первый dict item.
        rt_world.places = {bid: (float(E_CATALOG[bid]["x"]), float(E_CATALOG[bid]["y"]))
                           for bid in places if bid in E_CATALOG}
        saved = await KWS.load_position(_rt_primary(), uid)
        spawn = (saved[0], saved[1]) if saved else KW.load_pos(root, uid)
        if spawn is None:
            char = root.get("kumar_world", {}).get("chars", {}).get(str(uid), {})
            spawn = rt_world.places.get(char.get("place"))

        async def send(payload):
            await ws.send_json(payload)

        async def close():
            await ws.close()

        conn = await rt_hub.join(uid, send, close, time.monotonic(), spawn)
        try:
            async for m in ws:
                if m.type != WSMsgType.TEXT:
                    continue
                try:
                    data = json.loads(m.data)
                except ValueError:
                    data = None
                bike = KW.cooldown_for(api.B.get_global_data(), uid) < KW.MOVE_COOLDOWN   # решает сервер
                await rt_hub.handle(uid, data, time.monotonic(), bike=bike)
        finally:
            await rt_hub.leave(uid, time.monotonic(), conn)
        return ws

    app.router.add_post("/ws-ticket", ws_ticket_handler)
    app.router.add_get("/ws", ws_handler)
    app.router.add_get("/app", index)
    app.router.add_get("/app/", index)
    app.router.add_get("/latest-apk", latest_apk)
    app.router.add_get("/warehouse.js", warehouse_js)
    app.router.add_get("/city_map.js", city_map_js)
    app.router.add_get("/live_city.js", live_city_js)
    app.router.add_get("/launcher-photo", launcher_photo)
    app.router.add_get("/music/{tid}", music_file)
    app.router.add_post("/music_upload", music_upload)
    async def live_health(request):
        result = reply(LIVE.health(B, B.now_local().timestamp()))
        result.headers["Cache-Control"] = "no-store"
        return result

    app.router.add_get("/api/live_health", live_health)

    async def ultra_agent_health(request):
        from kumar_ultra_qa import health
        return web.json_response({"ok":True,"planner":health()},headers={"Cache-Control":"no-store"})

    app.router.add_get("/api/ultra_agent_health", ultra_agent_health)
    app.router.add_get("/api/{name}", handle)
    app.router.add_post("/api/{name}", handle)
