"""Мини-апп Кумара: API + раздача страницы. Использует игровую логику из bot.py."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import html as _html
import json
import os
import random
import re
import time
from collections import defaultdict, deque
from kumar_gameplay import Gameplay, RuleError
from types import SimpleNamespace
from urllib.parse import parse_qsl

HTML_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kumar_app.html")

SHOP_ITEMS = {
    "bat": (500, "🏏", "Складная бита", "+1% к победе в дуэлях (51%)"),
    "bulik": (1000, "🌬", "Булик", "Шанс находа на замуте 85%"),
    "flashlight": (6500, "🔦", "Фонарик", "Шанс находа на замуте 89%"),
    "glock": (20000, "🔫", "Glock", "Отстрел от копов на замуте (60%)"),
    "bmw_e39": (30000, "🚘", "BMW E39", "Замут за 5 секунд"),
    "boomer": (50000, "🖤", "Бумер", "Замут моментально"),
    "house": (50000, "🏡", "Дом на районе", "+5 000 авторитета навсегда"),
}
KEBAB_PRICE, KEBAB_SHOP_PRICE = 15, 100000
_TAG = re.compile(r"<[^>]+>")


def plain(text: str) -> str:
    return _html.unescape(_TAG.sub("", text or "")).strip()


def validate_init_data(init_data: str, bot_token: str, max_age: int = 86400, now: float | None = None):
    """Проверка подписи Telegram WebApp initData. Возвращает dict пользователя или None."""
    if not init_data or not bot_token:
        return None
    pairs = dict(parse_qsl(init_data, keep_blank_values=True))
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


class ApiError(Exception):
    pass


def _int(v, lo=None, hi=None) -> int:
    if isinstance(v, bool) or not isinstance(v, (int, str)) or (isinstance(v, str) and not re.fullmatch(r"\s*-?\d{1,12}\s*", v)):
        raise ApiError("Нужно целое число.")
    n = int(v)
    if (lo is not None and n < lo) or (hi is not None and n > hi):
        raise ApiError("Число вне допустимых границ.")
    return n


class KumarWebApi:
    def __init__(self, B):
        self.B = B

    # ---------- общее ----------
    def _econ(self, tg):
        return self.B.get_user_economy(int(tg["id"]), str(tg.get("first_name") or ""))

    def _user(self, tg):
        return SimpleNamespace(id=int(tg["id"]), first_name=str(tg.get("first_name") or ""))

    async def _save(self):
        await self.B.save_memory_to_storage()

    def _badges(self, econ):
        B, items = self.B, econ.get("items", [])
        out = ["🥙"] if B.has_kebab_shop(econ) else []
        out += ["🏡"] if "house" in items else []
        out += ["🖤"] if "boomer" in items else (["🚘"] if "bmw_e39" in items else [])
        out += ["🔫"] if "glock" in items else []
        out += ["🔦"] if "flashlight" in items else (["🌬"] if "bulik" in items else [])
        out += ["🏏"] if "bat" in items else []
        return out

    def _clan_brief(self, clan):
        if not clan:
            return None
        return {"id": clan["id"], "name": str(clan.get("name", "")), "emoji": clan.get("emoji") or "🏴",
                "members": len(clan.get("members", [])), "authority": int(clan.get("authority", 0)),
                "balance": int(clan.get("balance", 0))}

    def snapshot(self, tg) -> dict:
        B = self.B
        uid, econ = int(tg["id"]), self._econ(tg)
        now = B.now_local().timestamp()
        econ["last_active_ts"] = now
        auth, items = int(econ.get("authority", 0)), list(econ.get("items", []))
        cur = max(t for t, _ in B.TITLE_THRESHOLDS if t <= auth)
        nxt = next(((t, n) for t, n in B.TITLE_THRESHOLDS if t > auth), None)
        pet = B._pet_defaults(econ)
        quest = B.get_or_refresh_quest(econ)
        ks = None
        if B.has_kebab_shop(econ):
            biz = econ["kebab_shop"]
            gn, ga = B.get_kebab_shop_hourly_yield(biz)
            ks = {"napas": gn, "auth": ga, "bonus": B.get_kebab_shop_bonus_pct(biz)}
        events = [e for e in B.get_global_data().get("active_events", []) if float(e.get("ends_ts", 0)) > now]
        ev = None
        if events:
            e = events[0]
            ev = {"id": e["id"], "title": e.get("title", ""), "desc": e.get("desc", ""), "ends_ts": e["ends_ts"],
                  "joined": str(uid) in e.get("participants", {}),
                  "options": [{"id": o["id"], "label": o.get("label", "")} for o in e.get("options", [])]}
        last_free = float(econ.get("last_free_ts", 0) or 0)
        police = next((k for k, v in B.POLICE_ENCOUNTERS.items() if v.get("user_id") == uid), None)
        chance = min(95, B.get_zamut_win_chance(items) + B._pet_bonus(pet))
        return {
            "id": uid, "name": B.get_player_name(self._user(tg)), "nickname": str(econ.get("nickname") or ""),
            "balance": int(econ.get("balance", 0)), "authority": auth, "kebabs": int(econ.get("kebabs", 0)),
            "reputation": int(econ.get("reputation", 0)), "items": items, "badges": self._badges(econ),
            "title": B.get_title(auth), "title_next": nxt[1] if nxt else None,
            "title_pct": 100 if not nxt else int((auth - cur) * 100 / (nxt[0] - cur)),
            "title_left": 0 if not nxt else nxt[0] - auth,
            "titles": [[t, n] for t, n in B.TITLE_THRESHOLDS],
            "clan": self._clan_brief(B.get_clan(econ.get("clan_id"))),
            "free_ts": last_free + 86400, "now": now,
            "quest": quest, "event": ev, "kebab_shop": ks, "police": police,
            "pet": {"name": str(pet["name"]), "level": int(pet["level"]), "xp": int(pet["xp"]),
                    "xp_need": int(pet["level"]) * 50, "hunger": int(pet["hunger"]), "bonus": B._pet_bonus(pet)},
            "zamut": {"chance": chance, "wait": B.get_zamut_wait_seconds(items), "cost": 60},
            "shop": [{"id": k, "price": v[0], "emoji": v[1], "title": v[2], "desc": v[3], "owned": k in items}
                     for k, v in SHOP_ITEMS.items()],
            "has_kebab_shop": B.has_kebab_shop(econ), "kebab_shop_price": KEBAB_SHOP_PRICE,
        }

    # ---------- чтение ----------
    async def get_me(self, tg, _):
        self.B.accrue_kebab_shops()
        me = self.snapshot(tg)
        await self._save()
        return {"me": me}

    async def get_rating(self, tg, _):
        B = self.B
        rows = []
        for uid, e in B.get_global_data()["economy"].items():
            if isinstance(e, dict) and str(uid).isdigit():
                clan = B.get_clan(e.get("clan_id"))
                rows.append({"id": int(uid), "name": B.resolve_user_display_name(uid), "authority": int(e.get("authority", 0)),
                             "balance": int(e.get("balance", 0)), "kebabs": int(e.get("kebabs", 0)),
                             "title": B.get_title(int(e.get("authority", 0))), "badges": self._badges(e),
                             "clan": (clan.get("emoji") or "🏴") if clan else ""})
        rows.sort(key=lambda r: (r["authority"], r["balance"], r["kebabs"]), reverse=True)
        me = int(tg["id"])
        rank = next((i for i, r in enumerate(rows, 1) if r["id"] == me), None)
        return {"top": rows[:30], "rank": rank, "total": len(rows)}

    async def get_district(self, tg, _):
        B = self.B
        rank = B._daily_rank_data()
        base, out = rank.get("baseline", {}), []
        for uid, e in B.get_global_data()["economy"].items():
            if isinstance(e, dict) and str(uid).isdigit():
                a = int(e.get("authority", 0))
                if a - int(base.get(uid, a)) > 0:
                    out.append({"id": int(uid), "name": B.resolve_user_display_name(uid), "gain": a - int(base.get(uid, a))})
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

    async def get_clans(self, tg, _):
        clans = [self._clan_brief(c) for c in self.B.get_global_data().get("clans", {}).values() if isinstance(c, dict)]
        return {"clans": sorted(clans, key=lambda c: c["members"], reverse=True)[:20]}

    async def get_gameplay(self, tg, _):
        result = Gameplay(self.B).view(int(tg['id']))
        await self._save()
        return result

    async def act_gameplay(self, tg, body):
        try:
            msg = Gameplay(self.B).act(int(tg['id']), str(body.get('action', '')), body)
        except RuleError as exc:
            raise ApiError(str(exc)) from exc
        await self._save()
        return {'msg': msg, 'kind': 'ok', 'gameplay': Gameplay(self.B).view(int(tg['id']))}

    # ---------- действия ----------
    async def act_free(self, tg, _):
        B, econ = self.B, self._econ(tg)
        now = B.now_local().timestamp()
        left = int(86400 - (now - float(econ.get("last_free_ts", 0) or 0)))
        if left > 0:
            raise ApiError(f"Следующий подгон через {left // 3600} ч {left % 3600 // 60} мин.")
        cur = max(0, int(econ["balance"]))
        reward = max(1, int(round(cur * random.uniform(0.04, 0.10))))
        if cur < 2000:
            reward = max(2000, reward)
        econ["balance"], econ["last_free_ts"] = cur + reward, now
        await self._save()
        return {"msg": f"🎁 +{reward} напасов", "kind": "win"}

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
            econ["kebab_shop"] = {"owned": True, "last_tick_ts": B.now_local().timestamp(), "worker_id": None,
                                  "wage_napas": 0, "wage_auth": 0, "repaired": False, "ads": False}
            await self._save()
            return {"msg": "🥙 Своя кебабная открыта!", "kind": "jackpot"}
        if item not in SHOP_ITEMS:
            raise ApiError("Неизвестный товар.")
        price, emoji, title, _d = SHOP_ITEMS[item]
        if item in econ["items"]:
            raise ApiError("Это у тебя уже есть.")
        if econ["balance"] < price:
            raise ApiError(f"Не хватает напасов: нужно {price}.")
        econ["balance"] -= price
        econ["items"].append(item)
        if item == "house":
            econ["authority"] += 5000
        await self._save()
        return {"msg": f"{emoji} {title} куплен!", "kind": "win"}

    async def act_zamut(self, tg, _):
        B, econ, uid = self.B, self._econ(tg), int(tg["id"])
        if uid in B.ACTIVE_ZAMUTS:
            raise ApiError("Ты уже на замуте.")
        if any(v.get("user_id") == uid for v in B.POLICE_ENCOUNTERS.values()):
            raise ApiError("Тебя уже приняли копы — разберись с ними.")
        if econ["balance"] < 60:
            raise ApiError("Для замута нужно минимум 60 напасов.")
        B.ACTIVE_ZAMUTS.add(uid)
        try:
            econ["balance"] -= 60
            await self._save()
            items, pet = econ.get("items", []), B._pet_defaults(econ)
            wait = B.get_zamut_wait_seconds(items)
            chance = min(95, B.get_zamut_win_chance(items) + B._pet_bonus(pet))
            if wait:
                await asyncio.sleep(wait)
            if random.random() < max(0.04, min(0.30, 0.10 - int(econ.get("reputation", 0)) * 0.001)):
                enc = os.urandom(4).hex()
                B.POLICE_ENCOUNTERS[enc] = {"user_id": uid, "created_ts": time.time()}
                if len(B.POLICE_ENCOUNTERS) > 150:
                    B.POLICE_ENCOUNTERS.pop(next(iter(B.POLICE_ENCOUNTERS)), None)
                return {"outcome": "police", "msg": "🚨 Облава! Тебя поймала полиция.", "kind": "err"}
            if random.random() < (100 - chance) / 100.0:
                await self._save()
                return {"outcome": "fail", "msg": "❌ Ненаход. 60 напасов улетели в трубу.", "kind": "err"}
            profit = random.randint(45, 120)
            econ["balance"] += profit
            econ["authority"] += 10
            econ["zamuts_done"] = int(econ.get("zamuts_done", 0)) + 1
            foreign = [p for p in B._territories().values() if p.get("clan_id") and p.get("clan_id") != econ.get("clan_id")]
            if foreign:
                owner = B.get_clan(random.choice(foreign).get("clan_id"))
                if owner:
                    owner["balance"] = int(owner.get("balance", 0)) + max(1, int(profit * 0.05))
            q = B.add_quest_progress(econ, "zamuts", 1)
            B.add_quest_progress(econ, "earn", profit)
            await self._save()
            return {"outcome": "win", "profit": profit, "kind": "win",
                    "msg": f"🔥 Замут прошёл: +{profit} напасов, +10 авторитета." + (f" {q}" if q else "")}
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
            gain, lost = pct(b0, 0.02), pct(a0, 0.80)
            econ["balance"], econ["authority"] = b0 + gain, max(0, a0 - lost)
            msg, kind = f"🐀 Сдал кентов: +{gain} напасов, −{lost} авторитета.", "err"
        elif random.random() < (0.60 if action == "shoot" else 0.55):
            ga, gb = (pct(a0, 0.05), pct(b0, 0.03)) if action == "shoot" else (0, 0)
            econ["authority"], econ["balance"] = a0 + ga, b0 + gb
            msg = f"🔫 Перестрелка выиграна: +{ga} авторитета, +{gb} напасов." if action == "shoot" else "🏃 Ушёл дворами, всё сохранил!"
            kind = "win"
        else:
            la, lb = pct(a0, 0.05), pct(b0, 0.06)
            econ["authority"], econ["balance"] = max(0, a0 - la), max(0, b0 - lb)
            msg, kind = f"🚔 Повязали: −{la} авторитета, −{lb} напасов.", "err"
        await self._save()
        return {"msg": msg, "kind": kind}

    async def act_casino(self, tg, b):
        B, econ = self.B, self._econ(tg)
        color = str(b.get("color", ""))
        bet = _int(b.get("bet"), 1)
        if color not in ("red", "black", "green"):
            raise ApiError("Выбери цвет.")
        if econ["balance"] < bet:
            raise ApiError("Не хватает напасов на ставку.")
        econ["balance"] -= bet
        r = random.random()
        landed = "red" if r < 0.4865 else "black" if r < 0.973 else "green"
        won = landed == color
        profit = (bet * 100 if landed == "green" else bet) if won else 0
        if won:
            econ["balance"] += bet + profit
        B.CASINO_BETS[int(tg["id"])] = bet
        await self._save()
        names = {"red": "красное", "black": "чёрное", "green": "зелёное"}
        return {"landed": landed, "won": won, "kind": ("jackpot" if landed == "green" else "win") if won else "err",
                "msg": f"Выпало {names[landed]}: " + (f"+{profit} напасов!" if won else f"−{bet} напасов.")}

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
        B, uid = self.B, str(tg["id"])
        now = B.now_local().timestamp()
        ev = next((e for e in B.get_global_data().get("active_events", []) if e.get("id") == b.get("event")), None)
        if not ev or float(ev.get("ends_ts", 0)) <= now:
            raise ApiError("Ивент уже закончился.")
        if uid in ev.get("participants", {}):
            raise ApiError("Ты уже участвуешь.")
        if not any(o.get("id") == b.get("option") for o in ev.get("options", [])):
            raise ApiError("Неизвестный вариант.")
        econ = self._econ(tg)
        ev.setdefault("participants", {})[uid] = {"option": b["option"], "bal0": int(econ["balance"]), "auth0": int(econ["authority"])}
        await self._save()
        return {"msg": "✅ Ты в деле! Результат придёт в личку бота.", "kind": "ok"}


class RateLimiter:
    def __init__(self, limit=30, window=10.0):
        self.limit, self.window, self.hits = limit, window, defaultdict(deque)

    def allow(self, key) -> bool:
        now, q = time.monotonic(), self.hits[key]
        while q and now - q[0] > self.window:
            q.popleft()
        if len(q) >= self.limit:
            return False
        q.append(now)
        return True


async def dispatch(api, limiter, method: str, name: str, auth_header: str, body):
    """Ядро обработки запроса: возвращает (http_status, dict)."""
    B, is_get = api.B, method == "GET"
    name = name.replace("/", "_")
    fn = None if name.startswith("_") else getattr(api, ("get_" if is_get else "act_") + name, None)
    if not fn:
        return 404, {"ok": False, "msg": "Нет такого метода"}
    tg = validate_init_data(auth_header[4:] if auth_header.lower().startswith("tma ") else "", B.BOT_TOKEN)
    if not tg:
        return 401, {"ok": False, "msg": "Открой мини-апп из Telegram"}
    if not limiter.allow(tg["id"]):
        return 429, {"ok": False, "msg": "Не так быстро, братан."}
    try:
        if not isinstance(body, dict):
            raise ApiError("Неверный запрос.")
        B.accrue_kebab_shops()
        res = await fn(tg, body)
        res.setdefault("ok", True)
    except ApiError as e:
        res = {"ok": False, "msg": str(e)}
    except Exception as e:  # не роняем бота из-за мини-аппа
        print(f"[webapp] {name}: {e!r}")
        res = {"ok": False, "msg": "Ошибка сервера, попробуй ещё раз."}
    if not is_get:
        try:
            res["me"] = api.snapshot(tg)
        except Exception as e:
            print(f"[webapp] snapshot: {e!r}")
    return 200, res


def register(app, B):
    """Подключает страницу /app и API /api/* к существующему aiohttp-приложению."""
    from aiohttp import web

    api, limiter = KumarWebApi(B), RateLimiter()

    def reply(data, status=200):
        return web.json_response(data, status=status, dumps=lambda o: json.dumps(o, ensure_ascii=False))

    async def index(request):
        try:
            with open(HTML_PATH, "rb") as f:
                body = f.read()
        except OSError:
            return web.Response(status=500, text="kumar_app.html не найден рядом с bot.py")
        return web.Response(body=body, content_type="text/html", charset="utf-8", headers={"Cache-Control": "no-store"})

    async def handle(request):
        body = {}
        if request.method != "GET":
            try:
                body = await request.json()
            except Exception:
                body = None
        status, data = await dispatch(api, limiter, request.method, request.match_info["name"],
                                      request.headers.get("Authorization", ""), body)
        return reply(data, status)

    app.router.add_get("/app", index)
    app.router.add_get("/app/", index)
    app.router.add_get("/api/{name}", handle)
    app.router.add_post("/api/{name}", handle)
