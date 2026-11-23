"""Жизнь Кумаргорода: голосование раз в 3 дня, мэр дня, слух дня (этап 1);
стадии карты, местные жители и погода (этап 2).

Всё здесь косметика и порядок событий. Экономику (напасы, казна, стоимости) не трогает:
ни одна функция модуля не вызывает debit/credit и не меняет баланс или казну.
Голосовать могут только участники города: владельцы и инвесторы зданий.
"""
from __future__ import annotations

import hashlib

import kumar_evolution as E
import kumar_fair as FA
import kumar_fire as FR


class LifeError(ValueError):
    pass


DAY = 86400
VOTE_PERIOD = 3 * DAY
KEEP_RESULTS = 10
RAIN_PERCENT = 35                # доля суток с дождём (косметика)

LAMPS = {"gold": "Золотой", "teal": "Бирюзовый", "violet": "Фиолетовый"}

RUMORS = (
    "говорят, в банке ночью кто-то считал напасы до утра",
    "баба Валя у школы клянётся, что видела, как зелёный фонарь моргнул дважды",
    "бригадир у ремонта обещал, что дорога будет готова быстрее, чем обычно",
    "в парке видели кошку, которая ходит только по дорожкам из казны",
    "кто-то из инвесторов купил мэрию, но никому не сказал, зачем",
    "на рынке шепчутся, что скоро здание подорожает",
    "у церкви нашли старую карту: на ней отмечен пустой участок у реки",
    "в казне завелась мышь, но она, говорят, честная и считает сама",
    "говорят, если город поднимется ещё на уровень, откроется новая улица",
    "на крыше банка видели мужика с биноклем, он тоже ждёт поднятия уровня",
)

# ---------- этап 2: местные жители ----------
# Статический список. Реплики выбираются по sha256 от ключа (неделя или уровень города),
# поэтому одинаковы для всех игроков и проверяемы тестами.
CHARACTERS = (
    {
        "id": "valya", "name": "Баба Валя", "emoji": "👵",
        "place": "school", "place_name": "у школы",
        "lines": {
            "event": (
                "неделя новая, милые, берегите напасы!",
                "вы бы видели, что творится у школы в понедельник утром.",
                "что за событие нам выпало? Ну, посмотрим, посмотрим.",
            ),
            "level": (
                "город растёт, а я всё ещё пью чай на той же лавке.",
                "ай да молодцы, уровень подняли. У школы теперь светлее.",
            ),
        },
    },
    {
        "id": "brigadir", "name": "Бригадир", "emoji": "👷",
        "place": "bridge", "place_name": "у ремонта дорог",
        "lines": {
            "repair": (
                "дорогу починим, если вложитесь. Лопату я уже нашёл.",
                "ремонт — это не магия, это напасы и терпение.",
            ),
            "level": (
                "новый уровень — значит, новые ямы на дорогах. Шучу. Почти.",
                "город поднялся, а асфальт всё ещё ждёт вас.",
            ),
        },
    },
)
_CHAR_BY_ID = {c["id"]: c for c in CHARACTERS}


# ---------- этап 3: легенды, тайное здание ----------
# Цепочка легенд: при достижении уровня — одна легенда, потом по одной в сутки.
LEGENDS = {
    2: ("на втором уровне под площадью нашли старый колодец.", "в колодце записка: «копайте глубже»."),
    3: ("у банка ночью видели свет в подвале, который не должен там гореть.", "подвал оказался складом старых чеков казны."),
    4: ("в парке посадили дерево, и оно за ночь выросло на метр.", "дерево помнит каждого, кто вкладывался у реки."),
    5: ("на пятом уровне город получил ключ от старого моста.", "ключ подходит к замку, которого пока никто не видел."),
    6: ("на рынке появился торговец, который продаёт только тишину.", "тишину покупают в основном мэры по вторникам."),
    7: ("говорят, семь фонарей на площади зажигаются сами, если город в порядке.", "восьмой фонарь пока спит."),
    8: ("в архиве нашли план города на сто лет вперёд.", "на плане стоит пустой квадрат с надписью «тайна»."),
    9: ("девятый уровень — и на крыше мэрии поселилась сова.", "сова каждое утро оставляет на перилах одну монету."),
    10: ("город достиг предела, и с башни слышно, как пульсирует казна.", "говорят, это сердце Кумаргорода, и оно бьётся ровно."),
}
SECRET_STEPS = (
    (300, "Первый вклад"),
    (1500, "Вторая тень"),
    (5000, "Тайна раскрыта"),
)
SECRET_BUILDING = {
    "title": "🔬 Тайная лаборатория",
    "story": "Под мэрией оказалась лаборатория. В журнале учёных записано, что напасы "
             "рождаются там, где люди верят в город, и что город вырастает быстрее, когда кто-то "
             "вкладывается без лишних вопросов.",
}


def _h(text: str) -> int:
    return int(hashlib.sha256(text.encode("utf-8")).hexdigest(), 16)


def _life(st: dict) -> dict:
    return st.setdefault("life", {"votes": {}, "results": [], "rumor_day": -1,
                                  "lamp": "gold", "featured": None, "mayor_day": -1})


def period(now: float) -> int:
    return int(now // VOTE_PERIOD)


def vote_options(st: dict, p: int) -> list[dict]:
    """Три варианта на период. Выбор только из текущего состояния города и номера периода,
    поэтому результат одинаков для всех игроков и проверяем."""
    opts = []
    cands = sorted(
        (E.stage_cost(bid, b["level"], E.cost_mult(st, bid)), bid)
        for bid, b in st["buildings"].items()
        if b["level"] < E.MAX_LEVEL and not b.get("disabled")
    )
    if cands:
        bid = cands[_h(f"b{p}") % min(3, len(cands))][1]
        d = E.CATALOG[bid]
        opts.append({"id": f"b:{bid}", "title": f"Улучшить: {d['emoji']} {d['name']}"})
    tpl = E.EVENT_TEMPLATES[_h(f"e{p}") % len(E.EVENT_TEMPLATES)]
    opts.append({"id": f"e:{tpl['id']}", "title": f"Событие на следующую неделю: {tpl['title']}"})
    lamp_keys = list(LAMPS)
    lamp = lamp_keys[_h(f"l{p}") % len(lamp_keys)]
    opts.append({"id": f"l:{lamp}", "title": f"Фонарь на площади: {LAMPS[lamp]}"})
    return opts


def _tally(votes: dict) -> dict:
    out: dict[str, int] = {}
    for opt in votes.values():
        out[opt] = out.get(opt, 0) + 1
    return out


def cast_vote(st: dict, uid: int, option_id: str, now: float) -> None:
    if int(uid) not in E.audience(st):
        raise LifeError("Голосовать могут инвесторы и владельцы зданий.")
    p = period(now)
    if option_id not in {o["id"] for o in vote_options(st, p)}:
        raise LifeError("Такого варианта в этом голосовании нет.")
    _life(st)["votes"].setdefault(str(p), {})[str(int(uid))] = option_id


def resolve(st: dict, now: float) -> list[str]:
    """Закрывает завершённые голосования. Возвращает тексты новостей, если что-то решилось."""
    life = _life(st)
    cur = period(now)
    news = []
    for key in sorted(life["votes"].keys(), key=int):
        p = int(key)
        if p >= cur:
            continue
        tally = _tally(life["votes"][key])
        opts = vote_options(st, p)
        order = {o["id"]: i for i, o in enumerate(opts)}
        if tally:
            winner = min(tally, key=lambda o: (-tally[o], order.get(o, 99)))
            title = next((o["title"] for o in opts if o["id"] == winner), winner)
            _apply(st, winner, now)
            life["results"].append({"period": p, "title": title, "votes": tally[winner]})
            news.append(f"🗳️ Город решил: {title} ({tally[winner]} гол.)")
        del life["votes"][key]
    life["results"] = life["results"][-KEEP_RESULTS:]
    return news


def _apply(st: dict, option_id: str, now: float) -> None:
    kind, _, value = option_id.partition(":")
    life = _life(st)
    if kind == "b":
        life["featured"] = value
    elif kind == "e":
        try:
            E.set_event_plan(st, value, int(now // E.WEEK) + 1, now)
        except E.EvolutionError:
            pass
    elif kind == "l":
        life["lamp"] = value


def daily(st: dict, now: float, name_of) -> list[str]:
    """Раз в сутки: слух дня и мэр дня. Идемпотентно."""
    life = _life(st)
    day = int(now // DAY)
    news = []
    if life["rumor_day"] != day:
        life["rumor_day"] = day
        text = RUMORS[_h(f"r{day}") % len(RUMORS)]
        news.append(f"🗞 Слух дня: {text}")
    if life["mayor_day"] != day:
        life["mayor_day"] = day
        mayor_uid = mayor_of(st, now)
        if mayor_uid is not None:
            news.append(f"👑 Мэр дня: {name_of(mayor_uid)}")
    return news


def mayor_of(st: dict, now: float):
    cands = E.audience(st)
    if not cands:
        return None
    day = int(now // DAY)
    return cands[_h(f"m{day}") % len(cands)]


# ---------- этап 2: стадии, жители, погода ----------

def stage_of(level: int) -> str:
    """Стадия здания для цвета на карте. Пороги: 1, 3, 5, 10 уровень; 0 — руина.
    Дублируется в kumar_city_map.js (stageOf). Менять только вместе."""
    lv = int(level)
    if lv <= 0:
        return "ruined"
    if lv < 3:
        return "s1"
    if lv < 5:
        return "s3"
    if lv < 10:
        return "s5"
    return "s10"


def char_line(char_id: str, kind: str, key) -> str:
    """Реплика жителя. Детерминирована от (житель, вид реплики, ключ)."""
    pool = _CHAR_BY_ID[char_id]["lines"][kind]
    return pool[_h(f"{char_id}:{kind}:{key}") % len(pool)]


def event_speaker(template_id: str) -> tuple[str, str]:
    """Кто комментирует начало события недели: бригадир — ремонт дорог, баба Валя — остальное."""
    if template_id == "road_repair":
        return "brigadir", "repair"
    return "valya", "event"


def weather(now: float) -> dict:
    """Погода суток (UTC). Только косметика: на экономику не влияет."""
    day = int(now // DAY)
    kind = "rain" if _h(f"w{day}") % 100 < RAIN_PERCENT else "sun"
    return {"kind": kind, "day": day,
            "title": "🌧️ Дождь в городе" if kind == "rain" else "☀️ Солнечно в городе"}


def world_tick(st: dict, now: float) -> list[str]:
    """Новости жителей: начало события недели и повышение уровня города.
    Одна новость на событие и одна на повышение уровня. Идемпотентно."""
    life = _life(st)
    news = []
    ev = E.current_event(now, st)
    if life.get("event_seen") is None:
        life["event_seen"] = ev["key"]          # первый запуск: не объявляем уже идущую неделю
    elif life["event_seen"] != ev["key"]:
        life["event_seen"] = ev["key"]
        cid, kind = event_speaker(ev["template"]["id"])
        ch = _CHAR_BY_ID[cid]
        news.append(f"{ch['emoji']} {ch['name']}: «{char_line(cid, kind, ev['week'])}»")
    lvl = E.city_level(st)
    prev = life.get("level_seen")
    life["level_seen"] = lvl
    if prev is not None and lvl > prev:
        cid = "valya" if _h(f"lv{lvl}") % 2 == 0 else "brigadir"
        ch = _CHAR_BY_ID[cid]
        news.append(f"🎉 Город вырос до уровня {lvl}. {ch['emoji']} {ch['name']}: "
                    f"«{char_line(cid, 'level', lvl)}»")
        done = life.setdefault("legends_done", [])
        if lvl in LEGENDS and lvl not in done:
            done.append(lvl)
            life.setdefault("legend_queue", []).extend(LEGENDS[lvl])
    day = int(now // DAY)
    queue = life.setdefault("legend_queue", [])
    if life.get("legend_day") != day:
        life["legend_day"] = day
        if queue:
            news.append(f"📜 Легенда: {queue.pop(0)}")
    return news


def secret_view(st: dict, uid: int) -> dict:
    """Тайное здание: личная цепочка по сумме собственных вложений в город. Только показ."""
    me = str(int(uid))
    total = sum(int(b["investors"].get(me, 0)) for b in st["buildings"].values())
    steps = [{"need": n, "title": t, "done": total >= n} for n, t in SECRET_STEPS]
    unlocked = all(x["done"] for x in steps)
    return {
        "total": total,
        "steps": steps,
        "unlocked": unlocked,
        "building": {"title": SECRET_BUILDING["title"], "story": SECRET_BUILDING["story"]} if unlocked else None,
    }


def records_view(st: dict) -> dict:
    """Рекорды по журналу казны (последние записи): самый сильный приток за сутки и
    самая длинная серия дней без списаний из казны. Считается из журнала, без хранения."""
    log = st.get("treasury_log") or []
    inflow: dict[int, int] = {}
    outflow_days: set[int] = set()
    for e in log:
        d = int(e["ts"]) // DAY
        delta = int(e["delta"])
        if delta > 0:
            inflow[d] = inflow.get(d, 0) + delta
        elif delta < 0:
            outflow_days.add(d)
    best = None
    if inflow:
        bd = max(inflow, key=lambda d: (inflow[d], -d))
        best = {"day": bd, "amount": inflow[bd]}
    streak = 0
    if log:
        days = [int(e["ts"]) // DAY for e in log]
        lo, hi = max(min(days), max(days) - 365), max(days)
        cur = 0
        for d in range(lo, hi + 1):
            cur = 0 if d in outflow_days else cur + 1
            streak = max(streak, cur)
    return {"best_inflow": best, "calm_streak_days": streak}


def _map_view(st: dict) -> dict:
    life = _life(st)
    featured = life.get("featured")
    return {
        "featured": featured,
        "buildings": [
            {"id": bid, "level": int(b["level"]), "stage": stage_of(b["level"]), "featured": bid == featured}
            for bid, b in st["buildings"].items()
        ],
    }


def _characters_view(st: dict, now: float) -> list[dict]:
    ev = E.current_event(now, st)
    out = []
    for ch in CHARACTERS:
        if ch["id"] == "valya":
            kind, key = "event", ev["week"]
        elif ev["template"]["id"] == "road_repair":
            kind, key = "repair", ev["week"]
        else:
            kind, key = "level", E.city_level(st)
        out.append({"id": ch["id"], "name": ch["name"], "emoji": ch["emoji"],
                    "place": ch["place"], "place_name": ch["place_name"],
                    "kind": kind, "line": char_line(ch["id"], kind, key)})
    return out


def mayor_row(st: dict, now: float, name_of):
    """Мэр дня для рейтингов: {'id', 'name'} или None, если участников нет."""
    mu = mayor_of(st, now)
    return None if mu is None else {"id": mu, "name": name_of(mu)}


def view(st: dict, now: float, uid: int, name_of) -> dict:
    life = _life(st)
    p = period(now)
    opts = vote_options(st, p)
    tally = _tally(life["votes"].get(str(p), {}))
    my = life["votes"].get(str(p), {}).get(str(int(uid)))
    mu = mayor_of(st, now)
    return {
        "vote": {
            "period": p, "ends": (p + 1) * VOTE_PERIOD, "my": my,
            "options": [dict(o, votes=tally.get(o["id"], 0)) for o in opts],
            "can_vote": int(uid) in E.audience(st),
        },
        "mayor": None if mu is None else {"uid": mu, "name": name_of(mu), "until": (int(now // DAY) + 1) * DAY},
        "results": list(reversed(life["results"])),
        "featured": life.get("featured"),
        "lamp": {"id": life.get("lamp", "gold"), "name": LAMPS.get(life.get("lamp", "gold"), "Золотой")},
        "map": _map_view(st),
        "characters": _characters_view(st, now),
        "weather": weather(now),
        "fire": FR.view(st, now, uid),
        "fair": FA.view(st, now, uid),
        "secret": secret_view(st, uid),
        "records": records_view(st),
    }
