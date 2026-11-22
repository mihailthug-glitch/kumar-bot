"""Kumar Evolution (Кумаргород), этап 1: здания, восстановление, инвестиции,
уровни города, покупка и почасовые начисления.

Чистая логика: состояние — JSON-совместимый dict (хранится в get_global_data()
под ключом "evolution"), деньги двигаются через переданные колбэки, которые
реализуются через kumar_tx. Всё синхронно, без await: внутри одного процесса
каждая операция атомарна относительно других запросов asyncio.
"""
from __future__ import annotations

import math
from collections import deque

MAX_LEVEL = 10
NEWS_MAX = 100                  # сколько событий города хранить
CITY_NAMES = [
    "Руины", "Восстановленный город", "Развивающийся город", "Небольшой современный город",
    "Развитый город", "Крупный город", "Современный мегаполис", "Технологический город",
    "Развитый мегаполис", "Мировой центр", "Легендарный город будущего",
]
MAX_OFFLINE_HOURS = 24          # офлайн-начисления копятся не дольше суток
MIN_OP = 10                     # минимальный вклад
MAX_OP = 1_000_000              # максимальный вклад за одну операцию
UPGRADE_GROWTH = 1.6            # стоимость каждого следующего уровня растёт в 1.6 раза
LEVEL_BONUS = 0.25              # +25% почасового дохода за уровень сверх первого
AUTH_RATIO = 0.10               # авторитет = 10% от напасов (как у кебабной: 100/1000)
# Доли почасового бюджета здания
SHARE_OWNER = 0.45
SHARE_INVESTORS = 0.40
SHARE_TREASURY = 0.15           # городская казна (остаток тоже идёт в казну)
SALE_FEE = 0.05                 # комиссия казны при перепродаже здания игроком
WEEK = 7 * 24 * 3600            # события и недельный рейтинг: недели по UTC от эпохи
TREASURY_LOG_MAX = 300          # журнал движений казны (кольцевой)
WEEKLY_KEEP = 4                 # сколько недель хранить для рейтинга

# tier -> (восстановление, покупка, почасовой доход на 1 уровне)
TIERS = {
    "small":   (2_000,   6_000,     40),
    "medium":  (10_000,  30_000,   200),
    "large":   (40_000,  120_000,  700),
    "central": (150_000, 450_000,  2_000),
    "unique":  (400_000, 1_200_000, 4_000),
}

# id, название, эмодзи, категория, класс, обязательное?, x, y (координаты на карте 0..1000)
_RAW = [
    ("mayor", "Мэрия", "🏛️", "state", "central", True, 500, 420),
    ("bank", "Центральный банк", "🏦", "state", "central", True, 430, 380),
    ("post", "Главпочтамт", "🏤", "state", "large", True, 570, 380),
    ("school", "Школа", "🏫", "state", "medium", True, 300, 330),
    ("hospital", "Больница", "🏥", "state", "large", True, 700, 330),
    ("fire", "Пожарная станция", "🚒", "state", "medium", True, 260, 470),
    ("police", "Полицейский участок", "🚓", "state", "medium", True, 740, 470),
    ("supermarket", "Супермаркет", "🛒", "commercial", "medium", True, 380, 560),
    ("bakery", "Пекарня", "🥖", "commercial", "small", True, 620, 560),
    ("restaurant", "Ресторан", "🍽️", "commercial", "medium", False, 460, 620),
    ("hotel", "Отель", "🏨", "commercial", "large", False, 560, 640),
    ("business_center", "Бизнес-центр", "🏢", "commercial", "large", False, 500, 280),
    ("factory", "Завод", "🏭", "commercial", "large", False, 160, 620),
    ("house", "Жилой дом", "🏠", "residential", "small", True, 220, 560),
    ("complex", "Жилой комплекс", "🏢", "residential", "large", False, 800, 580),
    ("cottages", "Коттеджный район", "🏘️", "residential", "medium", False, 140, 300),
    ("park", "Центральный парк", "🌳", "city", "central", False, 500, 520),
    ("stadium", "Стадион", "⚽", "city", "unique", False, 840, 230),
    ("station", "Вокзал", "🚉", "city", "large", False, 120, 420),
    ("parking", "Парковка", "🚗", "city", "small", False, 660, 700),
    ("university", "Университет", "🎓", "city", "large", False, 330, 230),
    ("theatre", "Театр", "🎭", "city", "large", False, 660, 230),
    ("sports", "Спортивный центр", "🏋️", "city", "medium", False, 860, 420),
    ("bridge", "Центральный мост", "🌉", "city", "unique", False, 500, 740),
]


def _mk(row):
    bid, name, emoji, cat, tier, mandatory, x, y = row
    restore, buy, h1 = TIERS[tier]
    return {"id": bid, "name": name, "emoji": emoji, "category": cat, "tier": tier,
            "mandatory": mandatory, "x": x, "y": y,
            "restore_cost": restore, "buy_price": buy, "hourly_level1": h1}


CATALOG: dict[str, dict] = {r[0]: _mk(r) for r in _RAW}
assert len(CATALOG) == 24
MANDATORY = [b for b, d in CATALOG.items() if d["mandatory"]]


COST_MULT_MIN = 0.25             # админ может менять стоимость здания в этих пределах
COST_MULT_MAX = 4.0


def stage_cost(bid: str, level: int, mult: float = 1.0) -> int:
    """Сколько нужно вложить, чтобы поднять здание с level на level+1."""
    d = CATALOG[bid]
    if level <= 0:
        return int(round(d["restore_cost"] * mult))
    return int(round(d["restore_cost"] * UPGRADE_GROWTH ** level * mult))


def hourly_napas(bid: str, level: int) -> int:
    """Почасовой бюджет здания (напасы) на данном уровне."""
    if level <= 0:
        return 0
    base = CATALOG[bid]["hourly_level1"]
    return int(round(base * (1 + LEVEL_BONUS * (min(level, MAX_LEVEL) - 1))))


def hourly_authority(bid: str, level: int) -> int:
    return int(hourly_napas(bid, level) * AUTH_RATIO)


def purchase_price(bid: str, level: int, mult: float = 1.0) -> int:
    return int(round(CATALOG[bid]["buy_price"] * mult))


def cost_mult(st: dict, bid: str) -> float:
    return float((st.get("overrides") or {}).get(bid, {}).get("cost_mult", 1.0))


# ---------- состояние ----------------------------------------------------

def _new_building(bid: str, now: float) -> dict:
    return {"level": 0, "progress": 0, "owner_id": None, "purchased_price": 0,
            "investors": {}, "last_tick_ts": 0.0, "history": []}


def ensure_state(root: dict, now: float) -> dict:
    """Создаёт/дополняет состояние города. Безопасно вызывать много раз."""
    st = root.setdefault("evolution", {})
    st.setdefault("treasury", 0)
    st.setdefault("treasury_log", [])
    st.setdefault("created_ts", now)
    st.setdefault("req_ids", [])
    st.setdefault("news", [])
    st.setdefault("buildings", {})
    st.setdefault("overrides", {})      # админ: {bid: {"cost_mult": float}}
    st.setdefault("event_plan", {})     # админ: {week: template_id}
    for bid in CATALOG:
        st["buildings"].setdefault(bid, _new_building(bid, now))
    for bld in st["buildings"].values():
        bld.setdefault("sale_price", None)
        bld.setdefault("disabled", False)
    return st


def city_level(st: dict) -> int:
    """Уровень города = минимальный уровень среди обязательных зданий (0 — разрушен)."""
    levels = [st["buildings"][b]["level"] for b in MANDATORY]
    return max(0, min(MAX_LEVEL, min(levels)))


def _seen_req(st: dict, req_id: str) -> bool:
    """Уже успешно выполнен этот запрос? Защита от двойного клика и повторной отправки."""
    return bool(req_id) and req_id in st.get("req_ids", [])


def _mark_req(st: dict, req_id: str) -> None:
    """Запоминаем ID только после успешной операции: неудачную можно повторить."""
    if not req_id:
        return
    ids = st.setdefault("req_ids", [])
    ids.append(req_id)
    if len(ids) > 2000:
        del ids[:500]


def city_name(level: int) -> str:
    return CITY_NAMES[max(0, min(MAX_LEVEL, level))]


def _tre(st: dict, now: float, delta: int, reason: str) -> None:
    """Единственная точка изменения казны: меняет баланс и пишет журнал движений."""
    delta = int(delta)
    if not delta:
        return
    st["treasury"] = int(st.get("treasury", 0)) + delta
    log = st.setdefault("treasury_log", [])
    log.append({"ts": int(now), "delta": delta, "balance": int(st["treasury"]), "reason": reason})
    if len(log) > TREASURY_LOG_MAX:
        del log[:len(log) - TREASURY_LOG_MAX]


def _news(st: dict, now: float, text: str) -> None:
    news = st.setdefault("news", [])
    news.append({"ts": int(now), "text": text})
    if len(news) > NEWS_MAX:
        del news[:len(news) - NEWS_MAX]


def next_city_plan(st: dict) -> dict:
    """Что нужно сделать, чтобы город поднялся на следующий уровень.
    remaining — сколько напасов суммарно осталось по всем обязательным зданиям."""
    cur = city_level(st)
    if cur >= MAX_LEVEL:
        return {"target": None, "target_name": "", "remaining": 0, "missing": []}
    target = cur + 1
    missing, remaining = [], 0
    for bid in MANDATORY:
        b = st["buildings"][bid]
        if b["level"] >= target:
            continue
        need = sum(stage_cost(bid, lvl) for lvl in range(b["level"], target)) - b["progress"]
        remaining += max(0, need)
        missing.append({"id": bid, "name": CATALOG[bid]["name"], "emoji": CATALOG[bid]["emoji"],
                        "level": b["level"], "need": target, "remaining": max(0, need)})
    missing.sort(key=lambda m: (m["level"], m["name"]))
    return {"target": target, "target_name": city_name(target), "remaining": remaining, "missing": missing}


# ---------- кабинет инвестора -------------------------------------------

# ---------- события: награды платит КАЗНА, а не эмиссия ------------------
# Каждую неделю — одно событие по кругу. Награды берутся из казны (там копятся 15%
# дохода зданий), поэтому события не создают напасы из воздуха.
EVENT_TEMPLATES = [
    {"id": "city_day", "title": "🎉 День города", "kind": "claim",
     "desc": "Забери праздничную награду из казны. Чем выше уровень города, тем она больше."},
    {"id": "road_repair", "title": "🚧 Ремонт дорог", "kind": "quest", "goal": 1000, "reward": 400, "building": None,
     "desc": "Вложи за неделю в любые здания 1000 напасов и получи 400 из казны."},
    {"id": "bank_week", "title": "🏦 Банковская неделя", "kind": "quest", "goal": 2000, "reward": 600, "building": "bank",
     "desc": "Вложи за неделю 2000 напасов в Центральный банк и получи 600 из казны."},
    {"id": "eco_park", "title": "🌳 Экологическая акция", "kind": "quest", "goal": 500, "reward": 250, "building": "park",
     "desc": "Вложи за неделю 500 напасов в Центральный парк и получи 250 из казны."},
]


_TPL_BY_ID = {t["id"]: t for t in EVENT_TEMPLATES}


def template_for_week(st: dict | None, week: int) -> dict:
    """Событие недели: из плана админа, если он задан, иначе по кругу."""
    plan = ((st or {}).get("event_plan") or {}).get(str(week))
    if plan in _TPL_BY_ID:
        return _TPL_BY_ID[plan]
    return EVENT_TEMPLATES[week % len(EVENT_TEMPLATES)]


def current_event(now: float, st: dict | None = None) -> dict:
    week = int(now // WEEK)
    tpl = template_for_week(st, week)
    return {"key": f"{tpl['id']}:{week}", "week": week, "template": tpl,
            "start": week * WEEK, "end": (week + 1) * WEEK}


def _event_rec(st: dict, key: str) -> dict:
    return st.setdefault("events", {}).setdefault(key, {"progress": {}, "claimed": {}})


def _track(st: dict, uid: int, bid: str, amount: int, now: float) -> None:
    """Учёт вкладов для событий и недельного рейтинга. Вызывается после каждого успешного вклада."""
    key = str(int(uid))
    week = int(now // WEEK)
    weekly = st.setdefault("weekly", {}).setdefault(str(week), {})
    weekly[key] = int(weekly.get(key, 0)) + amount
    for old in [w for w in st["weekly"] if int(w) <= week - WEEKLY_KEEP]:
        del st["weekly"][old]
    ev = current_event(now, st)
    tpl = ev["template"]
    if tpl["kind"] == "quest" and (tpl.get("building") in (None, bid)):
        rec = _event_rec(st, ev["key"])
        rec["progress"][key] = int(rec["progress"].get(key, 0)) + amount


def event_view(st: dict, uid: int, now: float) -> dict:
    ev = current_event(now, st)
    tpl = ev["template"]
    rec = _event_rec(st, ev["key"])
    key = str(int(uid))
    progress = int(rec["progress"].get(key, 0))
    goal = tpl.get("goal", 0)
    lvl = city_level(st)
    if tpl["kind"] == "claim":
        reward = 300 + 30 * lvl
    else:
        reward = tpl["reward"]
    return {"id": tpl["id"], "title": tpl["title"], "desc": tpl["desc"], "kind": tpl["kind"],
            "end_ts": ev["end"], "goal": goal, "progress": progress,
            "claimable": (tpl["kind"] == "claim" or progress >= goal) and key not in rec["claimed"],
            "claimed": key in rec["claimed"], "reward": reward,
            "treasury": int(st.get("treasury", 0))}


def claim_event(st: dict, uid: int, now: float) -> int:
    """Забрать награду события. Возвращает сумму, которую нужно зачислить игроку.
    Деньги списываются из казны; если в казне меньше — выплата урезается, но не уходит в минус."""
    ev = current_event(now, st)
    rec = _event_rec(st, ev["key"])
    key = str(int(uid))
    if key in rec["claimed"]:
        raise EvolutionError("Награду этого события ты уже получил.")
    view = event_view(st, uid, now)
    if not view["claimable"]:
        raise EvolutionError(f"Ещё не выполнено: {view['progress']} из {view['goal']} напасов.")
    pay = min(view["reward"], int(st.get("treasury", 0)))
    if pay <= 0:
        raise EvolutionError("В казне города сейчас пусто. Попробуй позже.")
    _tre(st, now, -pay, f"награда: {ev['template']['title']}")
    rec["claimed"][key] = int(now)
    _news(st, now, f"🎁 {ev['template']['title']}: кто-то получил награду")
    return pay


def weekly_top(st: dict, now: float, limit: int = 10) -> list[dict]:
    week = str(int(now // WEEK))
    weekly = st.get("weekly", {}).get(week, {})
    rows = sorted(weekly.items(), key=lambda kv: -int(kv[1]))[:limit]
    return [{"id": k, "invested": int(v)} for k, v in rows]


# ---------- достижения (считаются из состояния, отдельно не хранятся) -----

ACHIEVEMENTS = [
    ("first_invest", "Первый вклад в город"),
    ("first_restored", "Первый восстановленный объект"),
    ("invest_10", "Инвестор 10 зданий"),
    ("first_owner", "Владелец первого здания"),
    ("school_helper", "Участник восстановления школы"),
    ("hospital_helper", "Участник восстановления больницы"),
    ("biggest_investor", "Крупнейший инвестор города"),
    ("city_5", "Строитель города уровня 5"),
    ("city_10", "Строитель города уровня 10"),
]


def achievements(st: dict, uid: int) -> list[dict]:
    key = str(int(uid))
    invested = {bid: int(b["investors"].get(key, 0)) for bid, b in st["buildings"].items()}
    invested = {k: v for k, v in invested.items() if v > 0}
    total_buildings = len(invested)
    owned = sum(1 for b in st["buildings"].values() if b["owner_id"] == key)
    lvl = city_level(st)
    top = leaderboards(st, 1)["investors"]
    flags = {
        "first_invest": bool(invested),
        "first_restored": any(st["buildings"][b]["level"] >= 1 for b in invested),
        "invest_10": total_buildings >= 10,
        "first_owner": owned >= 1,
        "school_helper": "school" in invested,
        "hospital_helper": "hospital" in invested,
        "biggest_investor": bool(top) and top[0]["id"] == key,
        "city_5": lvl >= 5 and bool(invested),
        "city_10": lvl >= MAX_LEVEL and bool(invested),
    }
    return [{"id": aid, "title": title, "done": flags[aid]} for aid, title in ACHIEVEMENTS]


def portfolio(st: dict, uid: int) -> dict:
    """Все вложения и владения игрока с ожидаемым доходом в час."""
    key = str(int(uid))
    items, total_inv, hour_n, hour_a, owned = [], 0, 0, 0, 0
    for bid, b in st["buildings"].items():
        mine = int(b["investors"].get(key, 0))
        is_owner = b["owner_id"] == key
        if not mine and not is_owner:
            continue
        dist = hourly_distribution(st, bid) if b["level"] >= 1 else None
        n = a = 0
        if dist:
            n += dist["investor_napas"].get(key, 0)
            a += dist["investor_authority"].get(key, 0)
            if is_owner:
                n += dist["owner_napas"]
                a += dist["owner_authority"]
        total = sum(int(v) for v in b["investors"].values())
        items.append({
            "id": bid, "name": CATALOG[bid]["name"], "emoji": CATALOG[bid]["emoji"],
            "level": b["level"], "invested": mine,
            "share": (mine / total) if total else 0.0,
            "is_owner": is_owner, "sale_price": b.get("sale_price"),
            "hour_napas": n, "hour_authority": a,
        })
        total_inv += mine
        hour_n += n
        hour_a += a
        owned += 1 if is_owner else 0
    items.sort(key=lambda i: (-i["hour_napas"], i["name"]))
    return {"items": items, "total_invested": total_inv, "owned": owned,
            "hour_napas": hour_n, "hour_authority": hour_a, "day_napas": hour_n * 24,
            "day_authority": hour_a * 24}


def leaderboards(st: dict, limit: int = 10) -> dict:
    """Топ инвесторов по сумме вложений и топ владельцев по числу зданий."""
    inv: dict[str, int] = {}
    owners: dict[str, int] = {}
    for b in st["buildings"].values():
        for k, v in b["investors"].items():
            inv[k] = inv.get(k, 0) + int(v)
        if b["owner_id"]:
            owners[b["owner_id"]] = owners.get(b["owner_id"], 0) + 1
    top_inv = sorted(inv.items(), key=lambda kv: -kv[1])[:limit]
    top_own = sorted(owners.items(), key=lambda kv: -kv[1])[:limit]
    return {"investors": [{"id": k, "invested": v} for k, v in top_inv],
            "owners": [{"id": k, "buildings": v} for k, v in top_own]}


def top_investors_of(st: dict, bid: str, limit: int = 5) -> list[dict]:
    b = st["buildings"][bid]
    return [{"id": k, "invested": int(v)} for k, v in
            sorted(b["investors"].items(), key=lambda kv: -int(kv[1]))[:limit]]


# ---------- перепродажа здания игроком ----------------------------------

def list_for_sale(st: dict, uid: int, bid: str, price, now: float) -> dict:
    _check_bid(bid)
    b = st["buildings"][bid]
    if b["owner_id"] != str(int(uid)):
        raise EvolutionError("Выставить на продажу может только владелец.")
    if price is None:
        b["sale_price"] = None
        _log(b, now, "снято с продажи")
        return {"sale_price": None}
    try:
        price = int(price)
    except (TypeError, ValueError):
        raise EvolutionError("Некорректная цена.")
    if price < MIN_OP or price > MAX_OP * 100:
        raise EvolutionError("Цена вне допустимых пределов.")
    b["sale_price"] = price
    _log(b, now, f"выставлено за {price}")
    return {"sale_price": price}


def buy_from_owner(st: dict, buyer: int, bid: str, now: float, debit, credit, req_id: str = "") -> dict:
    """Покупка выставленного здания у игрока. Деньги: покупатель -> продавец (минус комиссия казны).
    Доли инвесторов не меняются."""
    _check_bid(bid)
    if _seen_req(st, req_id):
        return {"duplicate": True}
    b = st["buildings"][bid]
    buyer_key = str(int(buyer))
    if b["owner_id"] is None:
        raise EvolutionError("Здание никому не принадлежит. Купи его у казны.")
    if b["owner_id"] == buyer_key:
        raise EvolutionError("Это твоё здание.")
    price = b.get("sale_price")
    if not price:
        raise EvolutionError("Здание сейчас не продаётся.")
    seller = b["owner_id"]
    fee = int(price * SALE_FEE)
    debit(price)                       # исключение = нет денег, ничего не меняем
    credit(int(seller), price - fee)
    _tre(st, now, fee, "комиссия при перепродаже здания")
    b["owner_id"] = buyer_key
    b["sale_price"] = None
    b["purchased_price"] = price
    _mark_req(st, req_id)
    _log(b, now, f"продано: {seller} -> {buyer_key} за {price}")
    _news(st, now, f"🤝 {CATALOG[bid]['name']} сменил владельца")
    return {"owner_id": buyer_key, "price": price, "seller_received": price - fee, "fee": fee}


def _log(b: dict, now: float, text: str) -> None:
    b["history"].append({"ts": int(now), "text": text})
    if len(b["history"]) > 200:
        del b["history"][:50]


class EvolutionError(ValueError):
    """Понятная пользователю ошибка."""


def _check_bid(bid: str) -> None:
    if bid not in CATALOG:
        raise EvolutionError("Такого здания нет в городе.")


def invest(st: dict, uid: int, bid: str, amount, now: float, debit, req_id: str = "") -> dict:
    """Вложение напасов в восстановление/улучшение.

    debit(amount) должен списать сумму у игрока и вернуть списанное или поднять
    исключение (недостаточно напасов). Списывается только то, что нужно для этапа.
    """
    _check_bid(bid)
    if _seen_req(st, req_id):
        return {"duplicate": True, "accepted": 0}
    try:
        amount = int(amount)
    except (TypeError, ValueError):
        raise EvolutionError("Некорректная сумма.")
    if amount < MIN_OP:
        raise EvolutionError(f"Минимальный вклад — {MIN_OP} напасов.")
    if amount > MAX_OP:
        raise EvolutionError(f"Максимальный вклад за одну операцию — {MAX_OP} напасов.")
    b = st["buildings"][bid]
    if b.get("disabled"):
        raise EvolutionError("Это здание сейчас отключено администрацией города.")
    if b["level"] >= MAX_LEVEL:
        raise EvolutionError("Здание уже на максимальном уровне.")
    cost = stage_cost(bid, b["level"], cost_mult(st, bid))
    remaining = cost - b["progress"]
    accepted = min(amount, remaining)          # лишнее не списываем
    taken = debit(accepted)                    # исключение = нет напасов, состояние не тронуто
    if taken != accepted:
        raise EvolutionError("Не удалось списать напасы.")
    _mark_req(st, req_id)
    key = str(int(uid))
    city_before = city_level(st)
    b["investors"][key] = int(b["investors"].get(key, 0)) + accepted
    b["progress"] += accepted
    _log(b, now, f"{key}: +{accepted}")
    _track(st, uid, bid, accepted, now)
    completed = False
    if b["progress"] >= cost:
        b["progress"] = 0
        b["level"] += 1
        completed = True
        if b["level"] == 1:
            b["last_tick_ts"] = now
        _log(b, now, f"уровень {b['level']}")
        _news(st, now, f"🏗️ {CATALOG[bid]['name']} теперь уровень {b['level']}")
        city_after = city_level(st)
        if city_after > city_before:
            _news(st, now, f"🏙️ Город поднялся до уровня {city_after}: {city_name(city_after)}!")
    return {"accepted": accepted, "remaining": max(0, cost - b["progress"]) if not completed else 0,
            "completed": completed, "level": b["level"], "returned": amount - accepted}


def buy(st: dict, uid: int, bid: str, now: float, debit, req_id: str = "") -> dict:
    """Покупка восстановленного здания. Один владелец, атомарно."""
    _check_bid(bid)
    if _seen_req(st, req_id):
        return {"duplicate": True}
    b = st["buildings"][bid]
    if b.get("disabled"):
        raise EvolutionError("Это здание сейчас отключено администрацией города.")
    if b["level"] < 1:
        raise EvolutionError("Сначала восстанови здание.")
    if b["owner_id"] is not None:
        raise EvolutionError("Здание уже принадлежит другому игроку.")
    price = purchase_price(bid, b["level"], cost_mult(st, bid))
    taken = debit(price)
    if taken != price:
        raise EvolutionError("Не удалось списать напасы.")
    _mark_req(st, req_id)
    b["owner_id"] = str(int(uid))
    b["purchased_price"] = price
    _tre(st, now, price, f"покупка здания: {CATALOG[bid]['name']}")   # выручка идёт в казну
    _log(b, now, f"владелец: {b['owner_id']} за {price}")
    return {"owner_id": b["owner_id"], "price": price}


def _split(total: int, weights: dict[str, int]) -> dict[str, int]:
    """Делит total пропорционально весам, остаток — тому, у кого больше веса."""
    s = sum(weights.values())
    if total <= 0 or s <= 0:
        return {}
    out = {k: total * w // s for k, w in weights.items()}
    rest = total - sum(out.values())
    if rest:
        out[max(weights, key=lambda k: weights[k])] += rest
    return out


def hourly_distribution(st: dict, bid: str) -> dict:
    """Что получает каждая сторона за один час работы здания (для показа и для начислений)."""
    b = st["buildings"][bid]
    napas = hourly_napas(bid, b["level"])
    auth = hourly_authority(bid, b["level"])
    owner_n = int(napas * SHARE_OWNER)
    inv_n = int(napas * SHARE_INVESTORS)
    treasury_n = napas - owner_n - inv_n
    investors_total = sum(int(v) for v in b["investors"].values())
    inv_w = {k: int(v) for k, v in b["investors"].items() if int(v) > 0}
    shares_n = _split(inv_n, inv_w) if investors_total else {}
    shares_a = _split(int(auth * SHARE_INVESTORS), inv_w) if investors_total else {}
    owner_auth = int(auth * SHARE_OWNER)
    treasury_auth = auth - owner_auth - int(auth * SHARE_INVESTORS)
    if not investors_total:
        # никто не вкладывался: доля инвесторов уходит казне, не пропадает
        treasury_n += inv_n
        treasury_auth += int(auth * SHARE_INVESTORS)
    if b["owner_id"] is None:
        # без владельца доля владельца тоже идёт казне
        treasury_n += owner_n
        treasury_auth += owner_auth
        owner_n = owner_auth = 0
    return {"napas": napas, "authority": auth, "owner_napas": owner_n, "owner_authority": owner_auth,
            "investor_napas": shares_n, "investor_authority": shares_a,
            "treasury_napas": treasury_n, "treasury_authority": treasury_auth}


def accrue(st: dict, now: float, credit) -> dict:
    """Почасовые начисления по всем зданиям. Идемпотентно: last_tick_ts двигается
    только на полностью начисленные часы. credit(uid, napas, auth, reason) — колбэк.
    Возвращает сводку и сколько напасов ушло в казну."""
    paid_hours = 0
    total_napas = 0
    treasury_in = 0
    for bid, b in st["buildings"].items():
        if b["level"] < 1 or b.get("disabled"):
            continue
        if b["last_tick_ts"] <= 0:
            b["last_tick_ts"] = now
            continue
        full = int((now - b["last_tick_ts"]) // 3600)
        if full <= 0:
            continue
        hours = min(full, MAX_OFFLINE_HOURS)
        per = hourly_distribution(st, bid)   # бюджет фиксирован: умножаем на число часов
        if per["owner_napas"] and b["owner_id"]:
            credit(int(b["owner_id"]), per["owner_napas"] * hours, per["owner_authority"] * hours, f"Кумаргород: владение {bid}")
        for uid_s, n in per["investor_napas"].items():
            credit(int(uid_s), n * hours, per["investor_authority"].get(uid_s, 0) * hours, f"Кумаргород: инвестиции {bid}")
        treasury_in += per["treasury_napas"] * hours
        total_napas += per["napas"] * hours
        paid_hours += hours
        # таймер: при превышении лимита офлайн-часы сверх MAX_OFFLINE_HOURS сгорают
        if full <= MAX_OFFLINE_HOURS:
            b["last_tick_ts"] = b["last_tick_ts"] + hours * 3600
        else:
            b["last_tick_ts"] = now - ((now - b["last_tick_ts"]) % 3600)
    if treasury_in:
        _tre(st, now, treasury_in, "доход зданий (15%)")
    return {"hours": paid_hours, "napas": total_napas}


def building_view(st: dict, bid: str, uid: int | None = None) -> dict:
    d = CATALOG[bid]
    b = st["buildings"][bid]
    cost = stage_cost(bid, b["level"]) if b["level"] < MAX_LEVEL else 0
    b.setdefault("sale_price", None)
    total_inv = sum(int(v) for v in b["investors"].values())
    my_inv = int(b["investors"].get(str(int(uid)), 0)) if uid is not None else 0
    if b["level"] == 0:
        status = "ruined"
    elif b["level"] >= MAX_LEVEL:
        status = "max"
    elif b["progress"] > 0 or b["level"] == 0:
        status = "in_progress"
    else:
        status = "restored"
    return {
        "id": bid, "name": d["name"], "emoji": d["emoji"], "category": d["category"], "tier": d["tier"],
        "mandatory": d["mandatory"], "x": d["x"], "y": d["y"],
        "level": b["level"], "max_level": MAX_LEVEL, "status": status,
        "stage_cost": cost, "stage_progress": b["progress"], "stage_remaining": max(0, cost - b["progress"]),
        "total_invested": total_inv, "investors_count": len(b["investors"]),
        "owner_id": b["owner_id"], "purchase_price": purchase_price(bid, b["level"]) if b["level"] >= 1 else d["buy_price"],
        "hourly": hourly_distribution(st, bid) if b["level"] >= 1 else None,
        "sale_price": b.get("sale_price"),
        "top_investors": top_investors_of(st, bid),
        "my_invested": my_inv,
        "my_share": (my_inv / total_inv) if total_inv else 0.0,
    }


# ---------- админка города (для всех админов) ----------------------------

def event_history(st: dict, now: float, weeks: int = WEEKLY_KEEP) -> list[dict]:
    """Завершённые события последних недель (без записи в состояние)."""
    week = int(now // WEEK)
    out = []
    for w in range(week - 1, week - 1 - weeks, -1):
        if w < 0:
            break
        tpl = template_for_week(st, w)
        rec = (st.get("events") or {}).get(f"{tpl['id']}:{w}") or {}
        progress = rec.get("progress") or {}
        out.append({
            "week": w, "start": w * WEEK, "id": tpl["id"], "title": tpl["title"], "kind": tpl["kind"],
            "goal": tpl.get("goal", 0), "participants": len(progress),
            "total_progress": int(sum(int(v) for v in progress.values())),
            "claims": len(rec.get("claimed") or {}),
        })
    return out


def set_event_plan(st: dict, template_id: str, week: int, now: float) -> dict:
    """Назначить событие на текущую или следующую неделю.
    Текущую неделю менять можно только пока по ней никто не вкладывался и не забирал награды,
    иначе прогресс игроков привязан к старому событию и пропадёт."""
    if template_id not in _TPL_BY_ID:
        raise EvolutionError("Нет такого события.")
    cur = int(now // WEEK)
    if week not in (cur, cur + 1):
        raise EvolutionError("Событие можно назначить на текущую или следующую неделю.")
    if week == cur:
        rec = (st.get("events") or {}).get(f"{template_for_week(st, cur)['id']}:{cur}") or {}
        if rec.get("progress") or rec.get("claimed"):
            raise EvolutionError("На этой неделе уже есть участники — менять событие поздно.")
    st.setdefault("event_plan", {})[str(week)] = template_id
    return {"week": week, "template_id": template_id, "title": _TPL_BY_ID[template_id]["title"]}


def set_cost_mult(st: dict, bid: str, mult) -> dict:
    _check_bid(bid)
    try:
        m = float(mult)
    except (TypeError, ValueError):
        raise EvolutionError("Некорректный множитель.")
    if not (COST_MULT_MIN <= m <= COST_MULT_MAX):
        raise EvolutionError(f"Множитель стоимости: от {COST_MULT_MIN} до {COST_MULT_MAX}.")
    old = cost_mult(st, bid)
    st.setdefault("overrides", {}).setdefault(bid, {})["cost_mult"] = round(m, 3)
    return {"old": old, "new": round(m, 3)}


def set_disabled(st: dict, bid: str, disabled: bool, now: float) -> dict:
    _check_bid(bid)
    if CATALOG[bid]["mandatory"] and disabled:
        raise EvolutionError("Обязательные здания нельзя отключить.")
    b = st["buildings"][bid]
    old = bool(b.get("disabled"))
    b["disabled"] = bool(disabled)
    _log(b, now, "отключено администрацией" if disabled else "включено администрацией")
    return {"old": old, "new": bool(disabled)}


def audience(st: dict) -> list[int]:
    """Игроки, которые участвуют в городе: владельцы и инвесторы любого здания."""
    ids: set[int] = set()
    for b in (st.get("buildings") or {}).values():
        if b.get("owner_id"):
            ids.add(int(b["owner_id"]))
        for k in (b.get("investors") or {}):
            ids.add(int(k))
    return sorted(ids)
