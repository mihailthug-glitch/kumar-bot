"""Kumar LIVE Territory: fictional, nonviolent competition on the existing city map.
Legacy city and ownership records never change; new territory income credits wallets.
All durable mutations and the existing daily LIVE credit share one fenced snapshot.
"""
from __future__ import annotations

import asyncio
import copy
import math
import secrets
import uuid
from collections import Counter
from datetime import timedelta

from kumar_evolution import CATALOG
import kumar_live as LIVE

STATE_KEY = "live_territory_v1"
# Municipal services, schools, hospitals, and transport remain shared civic spaces.
CLAIMABLE = frozenset({"supermarket", "bakery", "restaurant", "hotel", "business_center",
                       "factory", "house", "complex", "cottages", "stadium", "parking", "theatre", "sports"})
BATTLE_SECONDS = 6 * 3600
PEACE_SECONDS = 2 * 3600
BASE_SHIELD_SECONDS = 6 * 3600
MAX_CONTROL = 3
MAX_OWNED = 2
MAX_STARTS = 2
MAX_SUPPORT = 3
MAX_SIDE_VOTES = 15
CHALLENGE_TTL = 240
ROOM_TTL = 40
INCOME_INTERVAL = 3600
ROLES = (
    {"id": "architect", "label": "Разведчик", "icon": "scan", "track": "build", "description": "Находи сигналы на карте"},
    {"id": "merchant", "label": "Логист", "icon": "supply", "track": "trade", "description": "Собирай маршрут команды"},
    {"id": "organizer", "label": "Связной", "icon": "radio", "track": "community", "description": "Координируй участников"},
)
ROLE_MAP = {r["id"]: r for r in ROLES}
MODE_LABELS = {"protect": "Крыша", "own": "Владение", "challenge": "Битва"}
# Base stations are virtual game UI locations, not real-world actions.
STATIONS = (
    {"id": "board", "label": "Доска операций", "x": 50, "y": 24, "icon": "board"},
    {"id": "vault", "label": "Казна бригады", "x": 17, "y": 38, "icon": "vault"},
    {"id": "trophies", "label": "Трофеи", "x": 83, "y": 38, "icon": "trophy"},
    {"id": "table", "label": "Состав команды", "x": 50, "y": 57, "icon": "team"},
)
SPAWN = (50.0, 86.0)


# 28 rotating fictional briefings; actual influence/operations are used as
# context by the daily director, never personal identities or real-world details.
BRIEFINGS = (
 ("Район без лидера", "Дон Кумар объявляет новый сезон. Выбери точку на карте, собери команду и заяви о своём районе."),
 ("Первые знаки", "На улицах появились знаки бригад. Следи за картой и помоги своей команде закрепить влияние."),
 ("Связь с районом", "Команда разошлась по городу. Проверь сигналы, чтобы собрать участников в нужной точке."),
 ("Новый штаб", "Бригаде нужен свой дом. Закрепи владение зданием и открой штаб для своих."),
 ("Городские соперники", "Соседние бригады следят за картой. Выбирай, какую точку поддержать."),
 ("Ночные огни", "Под вечер активность на улицах растёт. Дон ждёт новостей от команды."),
 ("Итоги района", "Подведи итоги недели: кто закрепил влияние и кто помог команде сегодня."),
 ("Время команды", "Новым участникам нужна роль. Соберитесь на общей карте и пройдите сигнальное дело."),
 ("Точка сбора", "Выберите место встречи и проверьте связь. Все роли важны для команды."),
 ("Сильный штаб", "Навести порядок в своём районе можно только общими усилиями. Проверь операции и базу."),
 ("Соперничество", "Районы спорят за место в рейтинге. Кто сегодня окажется сильнее на карте?"),
 ("Дежурный патруль", "Сигналы поступают с разных зданий. Выбери свою точку и выполни игровое дело."),
 ("Перемирие", "Некоторые точки временно защищены. Пока действует перемирие, помогай на других участках."),
 ("Новый рубеж", "Итоги команды уже видны. Определи, какая операция достойна твоего вклада."),
 ("Район на связи", "Дон собирает сведения об активных точках. Сверь карту и выбери роль."),
 ("Улицы города", "Город меняется по решениям бригад. Посмотри, какие здания сейчас свободны."),
 ("Точка влияния", "Важны не только победы, но и постоянная работа команды. Отметься в операции."),
 ("Штаб в деле", "Свои могут встретиться внутри базы и посмотреть общие результаты."),
 ("Сигнальный маршрут", "Проверь узлы связи районов. Правильная последовательность засчитает твой вклад."),
 ("День соперников", "У каждой бригады свой маршрут. Поддержи свою сторону на карте."),
 ("История недели", "Командные результаты складываются в рейтинг. Не забывай про совместные дела."),
 ("Большой город", "Новые команды выходят на карту. Пригласи друзей, если хочешь усилить свой район."),
 ("Свой круг", "В штабе собирается команда. Кто сегодня на связи, а кто ещё не выполнил дело?"),
 ("Новый вызов", "На карте могут открыться новые операции. Проверь территориальные отметки."),
 ("Опора района", "Каждый игрок может принести пользу: даже одна роль важна для общей команды."),
 ("Владение", "Закреплённое здание может стать местом встречи. Следи за статусом базы."),
 ("Финальный раунд", "Время сверить позиции команд и завершить начатые операции."),
 ("Следующий сезон", "Город продолжит жить. Владения, награды и история команд останутся с вами."),
)

def briefing(root,day):
    title,scene=BRIEFINGS[max(0,(day-LIVE.START).days)%len(BRIEFINGS)]
    rec=(root.get("live_territory_director_2027") or {}).get(day.isoformat(),{})
    return {"title":title,"scene":rec.get("scene") or scene,"source":rec.get("source","script")}

class CityError(ValueError):
    pass


def _state(root):
    st = root.setdefault(STATE_KEY, {})
    for key, default in (("controls", {}), ("bases", {}), ("operations", {}),
                         ("days", {}), ("history", []), ("stats", {})):
        st.setdefault(key, default)
    return st


def _lookup_clan(root,cid):
    from kumar_live_don import CLAN_ID, clan
    return clan(root) if cid == CLAN_ID else root.get("clans", {}).get(cid)


def _clans(root):
    from kumar_live_don import CLAN_ID, clan
    real = root.get("clans", {})
    virtual = clan(root)
    return {**real, CLAN_ID:virtual} if virtual else real


def _clan(root, uid, econ):
    cid = str(econ.get("clan_id") or "")
    c = _lookup_clan(root,cid)
    return (cid, c) if isinstance(c, dict) and uid in c.get("members", []) else (None, None)


def _exists(root, cid):
    c = _lookup_clan(root,cid)
    return bool(isinstance(c, dict) and c.get("members"))


def _officer(uid, c):
    return bool(c and (c.get("owner_id") == uid or (c.get("roles") or {}).get(str(uid)) in ("boss", "leader", "deputy", "officer")))


def _public(root, cid):
    c = _lookup_clan(root,cid)
    if not isinstance(c, dict) or not c.get("members"):
        return None
    from kumar_clan_brand import badge, description
    return {"badge": badge(c), "description": description(c), "id": cid, "name": str(c.get("name", "Бригада"))[:32], "emoji": str(c.get("emoji", "🏴"))[:8],
            "member_count": len(c.get("members", [])), "ai": bool(c.get("ai"))}


def _counts(st, cid):
    controlled = [r for r in st["controls"].values() if r.get("clan") == cid]
    return len(controlled), sum(r.get("kind") == "owned" for r in controlled)


def _day(st, now):
    key = LIVE.day_at(now).isoformat()
    d = st["days"].setdefault(key, {"starts": {}, "support": {}})
    cutoff = (LIVE.day_at(now) - timedelta(days=3)).isoformat()
    for old in list(st["days"]):
        if old < cutoff:
            st["days"].pop(old, None)
    return d


def _score(op, cid):
    votes = [v for v in op.get("votes", {}).values() if v.get("clan") == cid]
    roles = {v["role"] for v in votes}
    return {"people": len(votes), "roles": len(roles), "score": len(votes)+len(roles),
            "qualified": len(votes) >= 2 and len(roles) >= 2,
            "role_counts": {r["id"]:sum(v["role"]==r["id"] for v in votes) for r in ROLES}}


def _record_result(st, site, op, now, outcome, winner=None):
    row = {"id": op["id"], "site": site, "mode": op["mode"], "attacker": op["attacker"],
           "defender": op.get("defender"), "winner": winner, "outcome": outcome,
           "ends_at": op["ends_at"], "at": now,
           "attack_score": _score(op, op["attacker"])["score"],
           "defense_score": _score(op, op.get("defender"))["score"]}
    st["history"].append(row)
    del st["history"][:-100]
    if winner is not None:
        stats = st["stats"].setdefault(winner, {"wins": 0, "captures": 0, "defenses": 0})
        stats["wins"] = int(stats.get("wins", 0))+1
        key = "defenses" if winner == op.get("defender") else "captures"
        stats[key] = int(stats.get(key, 0))+1


def hourly_income(site):
    """New district income is separate from historical personal investments."""
    return max(100, min(1000, int(CATALOG[site]["hourly_level1"]))) if site in CLAIMABLE else 0


def _income_members(root, cid):
    clan = _lookup_clan(root,cid) or {}
    economy = root.get("economy", {})
    return sorted({str(uid) for uid in clan.get("members", [])
                   if isinstance(economy.get(str(uid)), dict)
                   and str(economy[str(uid)].get("clan_id") or "") == cid})


def _pay_income(root, site, ctl, through):
    """Settle only complete hours. The paid-through cursor and wallet mutations
    are committed in the same fenced snapshot; no claims or client time.
    No retroactive accrual for controls predating this feature.
    """
    next_at = ctl.get("income_next")
    if type(next_at) not in (int, float) or not math.isfinite(next_at) or next_at <= 0:
        ctl["income_next"] = through + INCOME_INTERVAL
        ctl["income_ticks"] = 0
        return True
    if next_at > through:
        return False
    hours = int((through - next_at) // INCOME_INTERVAL) + 1
    members = _income_members(root, ctl["clan"])
    try:
        ticks = max(0, int(ctl.get("income_ticks", 0)))
    except (ValueError,TypeError,OverflowError):
        ticks = 0
    from kumar_live_don import CLAN_ID, virtual_credit
    if ctl["clan"]==CLAN_ID:
        virtual_credit(root,hourly_income(site)*hours)
    elif members:
        from kumar_tx import credit
        total = hourly_income(site)
        n = len(members)
        share, remainder = divmod(total, n)
        # Cycle the indivisible remainder across all members, including offline
        # players. Aggregate missed hours without looping over every hour.
        extras, tail = divmod(remainder * hours, n)
        offset = (ticks * remainder) % n
        staged = {}
        for index, uid in enumerate(members):
            amount = share * hours + extras + int((index-offset) % n < tail)
            if amount:
                e = copy.deepcopy(root["economy"][uid])
                credit(e, amount, reason="KUMAR LIVE: доход · "+CATALOG[site]["name"], now=through)
                staged[uid] = e
        for uid, e in staged.items():
            current = root["economy"][uid]
            current.clear()
            current.update(e)
    ctl["income_next"] = next_at+hours*INCOME_INTERVAL
    ctl["income_ticks"] = ticks+hours
    return True


def settle(root, now):
    """Prune dissolved clan ownership, finalize due battles exactly once."""
    st = _state(root)
    changed = False
    for cid in list(st["stats"]):
        if not _exists(root,cid):
            st["stats"].pop(cid,None);changed=True
    for site, ctl in list(st["controls"].items()):
        if site not in CLAIMABLE or not _exists(root, ctl.get("clan")):
            st["controls"].pop(site, None)
            changed = True
    for cid, b in list(st["bases"].items()):
        ctl = st["controls"].get(b.get("site"), {})
        if not _exists(root, cid) or ctl.get("clan") != cid or ctl.get("kind") != "owned":
            st["bases"].pop(cid, None)
            changed = True
    # Stable deadline order: capacity constraints cannot let parallel operations
    # exceed a clan's building cap at the instant they settle.
    for site, op in sorted(list(st["operations"].items()), key=lambda x:(x[1]["ends_at"], x[1]["id"])):
        atk, defender = op["attacker"], op.get("defender")
        if _exists(root, atk) and op["ends_at"] > now:
            continue
        st["operations"].pop(site, None)
        changed = True
        ctl = st["controls"].get(site)
        if not _exists(root, atk):
            _record_result(st, site, op, now, "cancelled")
            continue
        score, defense = _score(op, atk), _score(op, defender)
        mode = op["mode"]
        valid_target = ((mode == "protect" and ctl is None)
                        or (mode == "own" and ctl and ctl["clan"] == atk and ctl["kind"] == "protected")
                        or (mode == "challenge" and ctl and ctl["clan"] == defender))
        if not valid_target:
            _record_result(st, site, op, now, "changed")
            continue
        count, owned = _counts(st, atk)
        has_capacity = owned < MAX_OWNED if mode == "own" else count < MAX_CONTROL
        wins = score["qualified"] and (mode != "challenge" or score["score"] > defense["score"])
        if wins and has_capacity:
            kind = "owned" if mode == "own" else "protected"
            if mode == "own":
                # Same brigade keeps its uninterrupted income schedule.
                ctl.update(kind=kind, locked_until=now+PEACE_SECONDS)
            else:
                if ctl:
                    # An overdue capture must not credit the former brigade
                    # for intervals after the actual operation deadline.
                    _pay_income(root, site, ctl, min(now, op["ends_at"]))
                st["controls"][site] = {"clan": atk, "kind": kind, "since": now,
                                         "locked_until": now+PEACE_SECONDS,
                                         "income_next": now+INCOME_INTERVAL, "income_ticks": 0}
            if defender and st["bases"].get(defender, {}).get("site") == site:
                st["bases"].pop(defender, None)
            _record_result(st, site, op, now, "won", atk)
        else:
            if ctl:
                ctl["locked_until"] = max(float(ctl.get("locked_until", 0)), now+PEACE_SECONDS)
            # Defender must actually help to get a defense trophy; otherwise
            # inactivity or a tie still preserves the old control, not a win.
            active_defense = mode == "challenge" and defense["qualified"] and defense["score"] >= score["score"]
            _record_result(st, site, op, now, "capacity" if wins else "defended" if active_defense else "failed",
                           defender if active_defense else None)
    for site, ctl in st["controls"].items():
        changed = _pay_income(root, site, ctl, now) or changed
    return changed


def _operation_mode(st, site, cid):
    ctl = st["controls"].get(site)
    if not ctl:
        return "protect"
    if ctl["clan"] == cid:
        return "own" if ctl["kind"] == "protected" else None
    return "challenge"


def start(root, uid, econ, now, site, confirm):
    if confirm is not True:
        raise CityError("Подтверди запуск операции за здание.")
    if not isinstance(site, str) or site not in CLAIMABLE:
        raise CityError("Это общественная территория, за неё нельзя бороться.")
    cid, clan = _clan(root, uid, econ)
    if not _officer(uid, clan):
        raise CityError("Операцию открывает босс или заместитель.")
    if len(clan["members"]) < 2:
        raise CityError("Для захвата нужны минимум два участника бригады.")
    st = _state(root)
    if site in st["operations"]:
        raise CityError("Здесь уже идёт операция.")
    mode = _operation_mode(st, site, cid)
    if mode is None:
        raise CityError("Здание уже во владении твоей бригады.")
    count, owned = _counts(st, cid)
    if mode == "own" and owned >= MAX_OWNED or mode != "own" and count >= MAX_CONTROL:
        raise CityError("Лимит зданий бригады достигнут. Освободи одно из зданий.")
    ctl = st["controls"].get(site)
    if ctl and float(ctl.get("locked_until", 0)) > now:
        raise CityError("На здании действует перемирие.")
    defender = ctl.get("clan") if mode == "challenge" else None
    if defender:
        base = st["bases"].get(defender, {})
        if base.get("site") == site and float(base.get("shield_until", 0)) > now:
            raise CityError("База временно защищена.")
    day = _day(st, now)
    if int(day["starts"].get(cid, 0)) >= MAX_STARTS:
        raise CityError("Лимит новых операций бригады на сегодня исчерпан.")
    op = {"id": uuid.uuid4().hex[:12], "site": site, "mode": mode, "attacker": cid,
          "defender": defender, "started_at": now, "ends_at": now+BATTLE_SECONDS, "votes": {}}
    st["operations"][site] = op
    day["starts"][cid] = int(day["starts"].get(cid, 0))+1
    return op


def set_base(root, uid, econ, now, site, confirm):
    cid, c = _clan(root, uid, econ)
    if confirm is not True or not _officer(uid, c):
        raise CityError("Базу выбирает босс или заместитель после подтверждения.")
    st = _state(root)
    ctl = st["controls"].get(site, {}) if isinstance(site, str) else {}
    if ctl.get("clan") != cid or ctl.get("kind") != "owned":
        raise CityError("Базой может стать только здание во владении вашей бригады.")
    if site in st["operations"]:
        raise CityError("Нельзя менять базу во время битвы за это здание.")
    old = st["bases"].get(cid)
    if old and old["site"] == site:
        return False
    if old and (old["site"] in st["operations"] or float(old.get("shield_until", 0)) > now):
        raise CityError("Нельзя переносить базу пока действует её защита или идёт битва.")
    st["bases"][cid] = {"site": site, "since": now, "shield_until": now+BASE_SHIELD_SECONDS}
    return True


def release(root, uid, econ, site, confirm):
    cid, c = _clan(root, uid, econ)
    if confirm is not True or not _officer(uid, c):
        raise CityError("Освобождение здания подтверждает босс или заместитель.")
    st = _state(root)
    ctl = st["controls"].get(site, {}) if isinstance(site, str) else {}
    if ctl.get("clan") != cid or site in st["operations"]:
        raise CityError("Здание не ваше или сейчас идёт операция.")
    st["controls"].pop(site)
    if st["bases"].get(cid, {}).get("site") == site:
        st["bases"].pop(cid, None)


def _site_view(root, st, site, cid, now):
    # Uses coordinates/names from old city catalog, but does not mutate levels
    # or existing private ownership. This is purely the new territory map.
    meta = CATALOG[site]
    ctl = st["controls"].get(site)
    op = st["operations"].get(site)
    base = st["bases"].get(ctl["clan"], {}) if ctl else {}
    row = {k:meta[k] for k in ("id","name","emoji","category","tier","x","y")}
    row.update({"level":1, "status":"active", "claimable":site in CLAIMABLE,
                "control": {"clan": _public(root, ctl["clan"]), "kind":ctl["kind"],
                            "locked_until":ctl.get("locked_until", 0),
                            "mine":ctl["clan"]==cid,
                            "income_next":ctl.get("income_next",0),
                            "income_members":len((_lookup_clan(root,ctl["clan"]) or {}).get("members",[])) if (_lookup_clan(root,ctl["clan"]) or {}).get("ai") else len(_income_members(root,ctl["clan"]))} if ctl else None,
                "hourly_income":hourly_income(site),
                "base":bool(base.get("site")==site),
                "shield_until":base.get("shield_until",0) if base.get("site")==site else 0,
                "operation": None})
    if op:
        row["operation"] = {"id":op["id"], "mode":op["mode"], "ends_at":op["ends_at"],
                            "attacker":_public(root,op["attacker"]), "defender":_public(root,op.get("defender")),
                            "attack":_score(op,op["attacker"]), "defense":_score(op,op.get("defender"))}
    return row


def city_view(B, uid, econ, now):
    root = B.get_global_data()
    st = _state(root)
    cid, clan = _clan(root, uid, econ)
    day = st["days"].get(LIVE.day_at(now).isoformat(), {})
    buildings = [_site_view(root, st, site, cid, now) for site in CATALOG]
    # Per-viewer details should not include other players' raw votes or IDs.
    for row in buildings:
        op = st["operations"].get(row["id"])
        if op:
            row["operation"]["mine"] = str(uid) in op["votes"]
            row["operation"]["can_support"] = bool(cid and cid in (op["attacker"], op.get("defender")) and str(uid) not in op["votes"])
    ranks = []
    for key, c in _clans(root).items():
        if not isinstance(c, dict) or not c.get("members"):
            continue
        key = str(key)
        count, owned = _counts(st,key)
        base = st["bases"].get(key)
        if count or key in st["stats"] or key == cid or c.get("ai"):
            ranks.append({**_public(root,key), "controlled":count,"owned":owned,
                          "base":base.get("site") if base else None,
                          "influence":count+owned*2+(2 if base else 0),
                          "wins":int(st["stats"].get(key,{}).get("wins",0))})
    ranks.sort(key=lambda x:(-x["influence"],-x["wins"],x["id"]))
    history = [{**{k:r[k] for k in ("id","site","mode","outcome","at","attack_score","defense_score")},
                "attacker":_public(root,r["attacker"]), "defender":_public(root,r["defender"]),
                "winner":_public(root,r["winner"])} for r in reversed(st["history"][-12:])]
    return {"buildings":buildings,"city_level":4,"city_name":"KUMAR LIVE","npcs":[],
            "today":LIVE.day_at(now).isoformat(),"now":now,"roles":list(ROLES),
            "battle_seconds":BATTLE_SECONDS,"max_control":MAX_CONTROL,"max_side_votes":MAX_SIDE_VOTES,"max_owned":MAX_OWNED,
            "team": {**_public(root,cid),"officer":_officer(uid,clan),
                     "base":st["bases"].get(cid),"control_count":_counts(st,cid)[0],
                     "owned_count":_counts(st,cid)[1],
                     "hourly_income":sum(hourly_income(k) for k,v in st["controls"].items() if v["clan"]==cid),
                     "income_members":len(_income_members(root,cid)),
                     "income_next":min((v.get("income_next",now+INCOME_INTERVAL) for v in st["controls"].values() if v["clan"]==cid), default=0),
                     "starts_left":max(0,MAX_STARTS-int(day.get("starts",{}).get(cid,0)))} if clan else None,
            "daily_done":LIVE._personal(econ).get("day")==LIVE.day_at(now).isoformat(),
            "supports_left":max(0,MAX_SUPPORT-int(day.get("support",{}).get(str(uid),0))),
            "ranks":ranks[:20],"history":history,"briefing":briefing(root,LIVE.day_at(now)),
            "don":__import__("kumar_live_don").public_profile(root,now)}


def _pattern(role):
    rng = secrets.SystemRandom()
    if role == "merchant":
        # Four distinct adjacent grid cells create a small route puzzle.
        route = [rng.randrange(9)]
        while len(route) < 4:
            n=route[-1];x,y=n%3,n//3
            valid=[v for v in range(9) if v not in route and abs(v%3-x)+abs(v//3-y)==1]
            route.append(rng.choice(valid))
        return route,"route"
    return rng.sample(range(9),3), "reverse" if role=="organizer" else "repeat"


class CityEngine:
    def __init__(self):
        self.lock = asyncio.Lock()
        self.wake = asyncio.Event()
        self.dirty = False
        self.challenges = {}      # one active short-lived puzzle per player
        self.rooms = {}           # ephemeral clan base presence, never saved

    async def _save(self,B):
        if self.dirty:
            await B.save_memory_to_storage(force=True, reason="Kumar LIVE: территория")
            self.dirty = False

    def _expire(self, now):
        for uid, challenge in list(self.challenges.items()):
            if challenge["expires_at"] <= now:
                self.challenges.pop(uid,None)
        for key, p in list(self.rooms.items()):
            if now-p["seen"]>ROOM_TTL:
                self.rooms.pop(key,None)

    def _eligible(self, root, st, uid, econ, now, site, kind, expected_op=None):
        cid,c = _clan(root,uid,econ)
        if kind == "patrol":
            if LIVE._personal(econ).get("day") == LIVE.day_at(now).isoformat():
                raise CityError("Сегодняшний патруль уже засчитан.")
            if site not in CATALOG:
                raise CityError("Неизвестный район.")
            return cid,None
        if kind != "battle":
            raise CityError("Неизвестный тип операции.")
        op = st["operations"].get(site)
        if not op or op["ends_at"] <= now or expected_op is not None and op["id"] != expected_op:
            raise CityError("Эта операция уже закончилась.")
        if not cid or cid not in (op["attacker"],op.get("defender")):
            raise CityError("Эта битва не вашей бригады.")
        if str(uid) in op["votes"]:
            raise CityError("Твой вклад в эту операцию уже засчитан.")
        if _score(op,cid)["people"] >= MAX_SIDE_VOTES:
            raise CityError("Сторона уже собрала максимум участников.")
        d = st["days"].get(LIVE.day_at(now).isoformat(), {})
        if int(d.get("support",{}).get(str(uid),0)) >= MAX_SUPPORT:
            raise CityError("Сегодня ты уже участвовал в трёх битвах.")
        return cid,op

    def _challenge(self, root, st, uid, econ, now, body):
        self._expire(now)
        site,kind,role = (body.get(k) for k in ("site","kind","role"))
        if not all(isinstance(v,str) for v in (site,kind,role)) or role not in ROLE_MAP:
            raise CityError("Выбери игровую роль.")
        cid,op = self._eligible(root,st,uid,econ,now,site,kind)
        existing = self.challenges.get(uid)
        op_id = op["id"] if op else None
        if existing and (existing["site"],existing["kind"],existing["role"],existing["op"],existing["clan"]) == (site,kind,role,op_id,cid):
            q = existing
        else:
            sequence, rule = _pattern(role)
            q = {"token":secrets.token_urlsafe(24),"sequence":sequence,"rule":rule,
                 "expires_at":now+CHALLENGE_TTL,"ready_at":now+1.2,"attempts":0,
                 "day":LIVE.day_at(now).isoformat(),"site":site,"kind":kind,"role":role,"op":op_id,"clan":cid}
            self.challenges[uid]=q
        return {k:q[k] for k in ("token","sequence","rule","expires_at","site","kind","role")}

    def _submit(self,B,root,st,uid,econ,now,body):
        self._expire(now)
        q = self.challenges.get(uid)
        token = body.get("token")
        if not q or not isinstance(token,str) or not secrets.compare_digest(q["token"],token) or q["day"] != LIVE.day_at(now).isoformat():
            raise CityError("Задание истекло. Открой новую операцию.")
        if now < q["ready_at"]:
            raise CityError("Дай сигналам появиться на поле.")
        cid,op = self._eligible(root,st,uid,econ,now,q["site"],q["kind"],q["op"])
        if cid != q["clan"]:
            raise CityError("Состав изменился. Открой задание заново.")
        answer = body.get("sequence")
        expected=list(reversed(q["sequence"])) if q["rule"]=="reverse" else q["sequence"]
        if not isinstance(answer,list) or len(answer)!=len(expected) or any(type(v) is not int for v in answer) or answer!=expected:
            q["attempts"] += 1
            if q["attempts"] >= 3:
                self.challenges.pop(uid,None)
            return {"valid":False,"msg":"Сигналы не совпали. Попробуй ещё раз.","expired":q["attempts"]>=3}
        # Only the verified puzzle reaches the existing daily/weekly ledger.
        first_today=LIVE._personal(econ).get("day")!=LIVE.day_at(now).isoformat()
        daily=True
        if first_today:
            try:
                LIVE.record_gameplay(B,uid,econ,now,q["role"],ROLE_MAP[q["role"]]["track"],cid)
            except LIVE.LiveError as exc:
                if not op:
                    self.challenges.pop(uid,None)
                    raise CityError(str(exc)) from exc
                daily=False
        if op:
            op["votes"][str(uid)]={"clan":cid,"role":q["role"]}
            day = _day(st,now)
            day["support"][str(uid)] = int(day["support"].get(str(uid),0))+1
        self.challenges.pop(uid,None)
        self.dirty=True
        return {"valid":True,"msg":"Операция выполнена! Твой вклад записан." if op else "Патруль завершён!",
                "daily_counted":bool(first_today and daily),"kind":q["kind"],"site":q["site"]}

    def _base_access(self,root,st,uid,econ,now):
        cid,c = _clan(root,uid,econ)
        base = st["bases"].get(cid,{})
        site = base.get("site")
        control = st["controls"].get(site,{})
        if not c or not site or control.get("clan")!=cid or control.get("kind")!="owned":
            self.rooms.pop(uid,None)
            raise CityError("Вход в базу доступен только участникам владеющей бригады.")
        return cid,site,c

    def _room(self,B,root,st,uid,econ,now,action,body):
        self._expire(now)
        if action=="leave_base":
            self.rooms.pop(uid,None)
            return {"base":None}
        cid,site,c=self._base_access(root,st,uid,econ,now)
        current=self.rooms.get(uid)
        if action=="enter_base" or not current or current["clan"]!=cid or current["site"]!=site:
            if action!="enter_base":
                raise CityError("Сначала войди в базу заново.")
            current={"clan":cid,"site":site,"x":SPAWN[0],"y":SPAWN[1],"seen":now}
            self.rooms[uid]=current
        elif action=="base_sync":
            x,y=body.get("x"),body.get("y")
            if type(x) not in (int,float) or type(y) not in (int,float) or not math.isfinite(x) or not math.isfinite(y):
                raise CityError("Некорректная позиция.")
            # Purely visual, bounded movement; no economy effect.
            current["x"]=max(9.0,min(91.0,float(x)))
            current["y"]=max(12.0,min(90.0,float(y)))
            current["seen"]=now
        actors=[]
        for other,p in list(self.rooms.items()):
            if p["clan"]!=cid or p["site"]!=site:
                continue
            e=root.get("economy",{}).get(str(other),{})
            if _clan(root,other,e)[0]!=cid:
                self.rooms.pop(other,None)
                continue
            try:name=str(B.resolve_user_display_name(str(other),with_prefix=False))[:32]
            except Exception:name="Участник"
            actors.append({"id":str(other),"name":name,"x":p["x"],"y":p["y"],"me":uid==other})
        theme = ("lounge" if site in ("restaurant","hotel","bakery") else "industrial" if site in ("factory","parking") else
                 "loft" if site in ("house","complex","cottages") else "arena" if site in ("stadium","sports","theatre") else "office")
        return {"base":{"site":site,"title":CATALOG[site]["name"],"clan":_public(root,cid),"theme":theme,
                        "position":{"x":current["x"],"y":current["y"]},"actors":actors[:15],
                        "stations":list(STATIONS),"treasury":int(c.get("balance",0)),
                        "trophies":len((c.get("live_2027") or {}).get("award_trophies",{}))}}

    async def _prepare(self,B,root,now):
        # A request queued behind another save must not use a stale deadline.
        now=max(now,B.now_local().timestamp())
        self.dirty=settle(root,now) or self.dirty
        await self._save(B)
        current=max(now,B.now_local().timestamp())
        if current>now:
            self.dirty=settle(root,current) or self.dirty
            await self._save(B)
        return current

    async def view(self,B,uid,econ,now):
        async with self.lock:
            now=await self._prepare(B,B.get_global_data(),now)
            return {"city":city_view(B,uid,econ,now)}

    async def act(self,B,uid,econ,now,body):
        async with self.lock:
            root=B.get_global_data()
            now=await self._prepare(B,root,now)
            st=_state(root)
            a=body.get("action")
            if a=="challenge":
                return {"challenge":self._challenge(root,st,uid,econ,now,body)}
            if a in ("enter_base","base_sync","leave_base"):
                return self._room(B,root,st,uid,econ,now,a,body)
            if a=="start":
                start(root,uid,econ,now,body.get("site"),body.get("confirm"))
                self.dirty=True; self.wake.set(); result={"msg":"Операция открыта. Собирайте команду!"}
            elif a=="set_base":
                self.dirty=set_base(root,uid,econ,now,body.get("site"),body.get("confirm")) or self.dirty
                result={"msg":"Штаб открыт внутри здания."}
            elif a=="release":
                release(root,uid,econ,body.get("site"),body.get("confirm"))
                self.dirty=True;result={"msg":"Здание освобождено."}
            elif a=="submit":
                result=self._submit(B,root,st,uid,econ,now,body)
                if not result["valid"]:
                    return result
            else:
                raise CityError("Неизвестное действие.")
            await self._save(B)
            result["city"]=city_view(B,uid,econ,now)
            return result

    async def watch(self,B,can_run=lambda:True):
        while can_run():
            try:
                async with self.lock:
                    now=B.now_local().timestamp()
                    root=B.get_global_data()
                    self.dirty=settle(root,now) or self.dirty
                    await self._save(B)
                    state=_state(root)
                    deadlines=[op["ends_at"] for op in state["operations"].values()]
                    deadlines.extend(v["income_next"] for v in state["controls"].values() if v.get("income_next"))
                    delay=max(1,min(3600,min(deadlines)-now if deadlines else 3600))
                    self.wake.clear()
                try:await asyncio.wait_for(self.wake.wait(),timeout=delay)
                except asyncio.TimeoutError:pass
            except Exception as exc:
                print("[Kumar LIVE territory]",type(exc).__name__,flush=True)
                await asyncio.sleep(30)


ENGINE=CityEngine()
