"""KUMAR LIVE: asynchronous cooperative city story.
Existing clan membership is authoritative; bounded weekly prizes, no broadcasts; only a lightweight weekly settlement timer.
Shared story text is decorative; deterministic server rules own all progression.
"""
from __future__ import annotations

import asyncio
import base64
import copy
from collections import Counter
import hashlib
import hmac
import json
import re
from datetime import date, datetime, time as dt_time, timedelta
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Warsaw")
START = date(2027, 1, 1)
KEEP_DAYS = 35
WEEK_PRIZES = {1: (25000, "Дон недели"), 2: (15000, "Опора района"), 3: (10000, "Герой двора")}
MIN_PRIZE_DAYS = 2
MAX_TEAM_PRIZES = 15
ROLES = (
    ("architect", "Строитель", "Осмотри место и предложи, что построить."),
    ("merchant", "Предприниматель", "Продумай, как район будет себя обеспечивать."),
    ("organizer", "Организатор", "Собери идеи жителей и выбери направление."),
)
TRACKS = ("build", "trade", "community")
TRACK_LABELS = {"build": "Инфраструктура", "trade": "Бизнес", "community": "Сообщество"}
BRANCH_UPGRADES = {
    "build": ("Расширить площадь", "Освещение у нового объекта", "Удобные подходы", "Ремонт соседней улицы"),
    "trade": ("Новые торговые места", "Улучшенная логистика", "Партнёрская ярмарка", "Новый городской сервис"),
    "community": ("Клуб для соседей", "Совместный двор", "Мастер-класс жителей", "Уличный праздник"),
}
# Each episode has distinct decisions. The player's chosen track shapes the next chapter.
EPISODES = (
    ("Новая эпоха", "Пустырь у старого рынка", "Кумар собирает район. На месте пустыря можно создать что-то новое. Что станет первым символом вашей команды?", ("Мастерская", "Новый рынок", "Культурный центр")),
    ("Новая эпоха", "Первый квартал", "Жители возвращаются на улицы. Команде нужно решить, куда направить усилия после первого проекта.", ("Освещённая улица", "Кофейня", "Общественный двор")),
    ("Новая эпоха", "День открытия", "Первые посетители уже здесь. Сделайте район удобным, интересным и узнаваемым.", ("Площадь с навесом", "Ярмарка", "Уличный концерт")),
    ("Новая эпоха", "Городские связи", "Соседние дворы предложили совместный проект. Выберите, что объединит районы.", ("Велодорожка", "Торговый маршрут", "Общий праздник")),
    ("Новая эпоха", "После дождя", "После ночного ливня нужно восстановить привычный ритм. Никаких потерь баланса: здесь важен выбор команды.", ("Ремонт тротуаров", "Крытый рынок", "Пункт помощи")),
    ("Новая эпоха", "Ночной район", "Город просыпается вечером. Дайте старым улицам новое назначение.", ("Световой маршрут", "Ночная кофейня", "Кинопоказ")),
    ("Новая эпоха", "Итоги квартала", "Кумар предлагает закрепить результаты и подготовить район к следующей неделе.", ("Реконструкция фасадов", "Бизнес-инвестфорум", "День района")),
    ("Город возможностей", "Новые соседи", "В районе появились новые жители. Чем будет полезен ваш квартал?", ("Жилой двор", "Микромагазины", "Центр знакомства")),
    ("Город возможностей", "Маршрут будущего", "Город растёт. Как связать оживлённые районы?", ("Транспортный узел", "Логистический пункт", "Пеший маршрут")),
    ("Город возможностей", "Команда на старте", "Местным талантам нужно пространство для развития.", ("Мастерские", "Стартап-центр", "Студия творчества")),
    ("Город возможностей", "Перемены в центре", "Старинная площадь ждёт обновления. У каждого варианта есть своё назначение.", ("Новая сцена", "Фудмаркет", "Площадь встреч")),
    ("Город возможностей", "Большой фестиваль", "Район готовится принять гостей. Выберите главную часть программы.", ("Набережная", "Выставка бизнеса", "Музыкальный двор")),
    ("Город возможностей", "Умный квартал", "Жители обсуждают проекты, которые помогут городу жить удобнее.", ("Зелёный сквер", "Сервисный центр", "Библиотека идей")),
    ("Город возможностей", "Следующая глава", "Время выбрать направление перед новой неделей. История продолжится с результатами вашей команды.", ("Городская инфраструктура", "Деловой район", "Дом сообщества")),
    ("Большой район", "Первые соревнования", "У районов появилось общее пространство для дружеского соревнования. Как лучше представить команду?", ("Спортивная площадка", "Выставка проектов", "Дворовая лига")),
    ("Большой район", "Вечер открытий", "Улицы стали оживлённее. Жители предлагают новые способы провести вечер.", ("Театральная площадь", "Галерея магазинов", "Дворовой клуб")),
    ("Большой район", "Дорога к реке", "Старая набережная пустует. Команда может сделать её новой визитной карточкой.", ("Пешеходный мост", "Павильон кафе", "Летняя веранда")),
    ("Большой район", "Сделано руками", "Мастера района предложили провести день ремёсел.", ("Цех ремонта", "Лавки мастеров", "Школа ремёсел")),
    ("Большой район", "Зелёный маршрут", "Городские жители хотят больше уютных мест для прогулок.", ("Сад у школы", "Теплица", "Общественный огород")),
    ("Большой район", "Городская выставка", "Соседние дворы пришли посмотреть результаты. Какой проект показать первым?", ("Архитектурный павильон", "Ярмарка идей", "Клуб обмена опытом")),
    ("Большой район", "Новый рубеж", "Итоги командной работы уже заметны. Выберите проект, который останется на годы.", ("Новая улица", "Торговый центр", "Городская сцена")),
    ("Будущее Кумара", "Утро большого города", "Поток жителей растёт. У каждого района теперь свои потребности.", ("Обновление остановок", "Сеть кофейных", "Двор для встреч")),
    ("Будущее Кумара", "Письма из соседнего района", "Соседи предложили совместное развитие.", ("Общественный маршрут", "Общий рынок", "Межрайонный клуб")),
    ("Будущее Кумара", "Огни на горизонте", "К вечеру город меняется. На что направить новую энергию?", ("Освещение парка", "Вечерняя ярмарка", "Фестиваль света")),
    ("Будущее Кумара", "День будущих проектов", "Молодые жители предлагают идеи. Выберите одну для следующего шага.", ("Роботизированная мастерская", "Центр технологий", "Лаборатория творчества")),
    ("Будущее Кумара", "Город без границ", "Пора объединить разные части города.", ("Пешеходная сеть", "Сеть местных услуг", "Открытый городской форум")),
    ("Будущее Кумара", "История района", "Кумар собирает достижения команды за месяц.", ("Мемориальная площадь", "Выставка бизнеса", "Музей района")),
    ("Будущее Кумара", "Новый сезон", "Район закончил первую большую главу. Дальше — новый виток развития.", ("План реконструкции", "План развития бизнеса", "План общих проектов")),
)

# Role contracts are short, deterministic planning puzzles. They do not use
# currency or require other players to be online simultaneously. Each has 3
# necessary steps and one distraction. Choices are valid only in server order.
CONTRACTS = {
    "architect": (
        ("Подготовить площадку", ("Осмотреть площадку", "Разметить план", "Начать работы"), "Заказать вывеску до осмотра"),
        ("Открыть доступ", ("Проверить проходы", "Убрать препятствия", "Установить указатели"), "Закрыть все входы"),
        ("Наладить освещение", ("Посчитать точки света", "Подготовить схему", "Проверить освещение"), "Выключить рабочие фонари"),
        ("Обновить двор", ("Согласовать границы", "Подготовить материалы", "Собрать площадку"), "Выбросить материалы"),
        ("Озеленить улицу", ("Изучить место", "Выбрать растения", "Подготовить посадку"), "Посадить без подготовки"),
        ("Проверить готовность", ("Осмотреть конструкцию", "Исправить недочёты", "Принять работу"), "Принять без осмотра"),
        ("Спроектировать маршрут", ("Найти начало и конец", "Проложить путь", "Проверить доступность"), "Выбрать путь наугад"),
    ),
    "merchant": (
        ("Запустить проект", ("Оценить спрос", "Распределить бюджет", "Объявить открытие"), "Закупить всё без плана"),
        ("Подготовить поставки", ("Составить перечень", "Согласовать поставку", "Принять товары"), "Выставить товар до поставки"),
        ("Устроить ярмарку", ("Определить ассортимент", "Подготовить места", "Пригласить посетителей"), "Закрыть вход гостям"),
        ("Наладить сервис", ("Выяснить потребности", "Настроить услугу", "Собрать отзывы"), "Игнорировать потребности"),
        ("Оценить развитие", ("Посчитать расходы", "Определить приоритеты", "Утвердить план"), "Списать всё без отчёта"),
        ("Подготовить событие", ("Запланировать ресурсы", "Договориться с участниками", "Запустить программу"), "Отменить договорённости"),
        ("Создать партнёрство", ("Найти партнёра", "Согласовать условия", "Запустить общий проект"), "Обещать без согласования"),
    ),
    "organizer": (
        ("Собрать команду", ("Узнать идеи жителей", "Распределить задачи", "Согласовать общее решение"), "Назначить задачи без обсуждения"),
        ("Устроить встречу", ("Выбрать удобное место", "Согласовать время", "Открыть встречу"), "Сообщить время после встречи"),
        ("Распределить помощь", ("Выяснить потребности", "Собрать добровольцев", "Передать помощь"), "Раздать помощь наугад"),
        ("Подготовить праздник", ("Собрать идеи", "Согласовать программу", "Открыть праздник"), "Отменить программу"),
        ("Решить спор", ("Выслушать стороны", "Найти общий вариант", "Подтвердить договорённость"), "Принять решение за всех"),
        ("Составить маршрут", ("Узнать участников", "Согласовать точки", "Начать прогулку"), "Скрыть маршрут"),
        ("Подвести итоги", ("Собрать результаты", "Обсудить выводы", "Выбрать следующий шаг"), "Пропустить результаты"),
    ),
}


def _contract(day, role):
    title, steps, distraction = CONTRACTS[role][max(0, (day - START).days) % len(CONTRACTS[role])]
    cards = [{"id": str(i+1), "label": label} for i, label in enumerate((*steps, distraction))]
    # Opaque identifiers and per-day ordering, not a client-provided answer.
    for card in cards:
        card["id"] = hashlib.sha256(f"{day}:{role}:{card['id']}".encode()).hexdigest()[:10]
    expected = [c["id"] for c in cards[:3]]
    cards.sort(key=lambda c: hashlib.sha256(f"order:{c['id']}".encode()).hexdigest())
    return {"title": title, "cards": cards, "count": 3}, expected


class LiveError(ValueError):
    pass


def day_at(now):
    return datetime.fromtimestamp(now, TZ).date()


def end_at(day):
    return datetime.combine(day + timedelta(days=1), dt_time.min, TZ).timestamp()


def week_at(day):
    return day - timedelta(days=day.weekday())


def _episode(day):
    return EPISODES[max(0, (day - START).days) % len(EPISODES)]


def _clan(B, uid, econ):
    clan = B.get_global_data().get("clans", {}).get(str(econ.get("clan_id") or ""))
    return clan if isinstance(clan, dict) and uid in clan.get("members", []) else None


def _live(c):
    return c.get("live_2027") or {}


def _daily_score(rec):
    if not rec:
        return 0
    if "summary" in rec:
        return int(rec["summary"]["score"])
    roles = {v["role"] for v in rec.get("votes", {}).values()}
    return len(roles) if len(roles) >= 2 else 0


def _winner(rec):
    if not rec:
        return None
    if "summary" in rec:
        return rec["summary"]["winner"]
    if not rec.get("votes"):
        return None
    votes = list(rec["votes"].values())
    # Deterministic tiebreak: first choice according to published option order.
    return max(TRACKS, key=lambda track: sum(v["track"] == track for v in votes))


def _summary(rec, key):
    if "summary" in rec:
        return dict(rec["summary"])
    votes = rec.get("votes", {})
    return {"day": key, "participants": len(votes), "roles": {r[0]: sum(v["role"] == r[0] for v in votes.values()) for r in ROLES},
            "choices": {t: sum(v["track"] == t for v in votes.values()) for t in TRACKS},
            "score": _daily_score(rec), "winner": _winner(rec)}


def _team_stats(c, day):
    st = _live(c)
    days = st.get("days", {})
    tracks = {t: int(st.get("archive_tracks", {}).get(t, 0)) for t in TRACKS}
    total = int(st.get("archive_score", 0))
    week = 0
    first = week_at(day).isoformat()
    end = day.isoformat()
    for key, rec in days.items():
        if key > end:
            continue
        score = _daily_score(rec)
        total += score
        if first <= key <= end:
            week += score
        # The decision becomes a permanent district milestone at midnight.
        if key < end and score:
            tracks[_winner(rec)] += 1
    return {"score": total, "week_score": week, "level": min(10, 1 + total // 9), "tracks": tracks}


def _prune(st, day):
    cutoff = (day - timedelta(days=KEEP_DAYS)).isoformat()
    for key in list(st["days"]):
        rec = st["days"][key]
        # Equally useful historical counts without keeping past player IDs.
        if key < week_at(day).isoformat() and "summary" not in rec:
            st["days"][key] = {"summary": _summary(rec, key), "project": rec.get("project", {})}
        if key < cutoff:
            rec = st["days"].pop(key)
            score = _daily_score(rec)
            st["archive_score"] = int(st.get("archive_score", 0)) + score
            if score:
                tracks = st.setdefault("archive_tracks", {})
                w = _winner(rec)
                tracks[w] = int(tracks.get(w, 0)) + 1


def _token_sig(secret, payload):
    return base64.urlsafe_b64encode(hmac.digest(str(secret).encode(), payload.encode(), "sha256")[:12]).decode().rstrip("=")


def make_invite(secret, clan_id, day):
    if not secret or not re.fullmatch(r"[a-f0-9]{8}", str(clan_id)):
        raise LiveError("Для этой бригады приглашение недоступно.")
    expires = (day + timedelta(days=7)).strftime("%Y%m%d")
    payload = f"live_{clan_id}_{expires}"
    return payload + "_" + _token_sig(secret, payload)


def verify_invite(secret, token, day):
    if not secret or not isinstance(token, str):
        return None
    match = re.fullmatch(r"(live_([a-f0-9]{8})_(\d{8}))_([A-Za-z0-9_-]{16})", token)
    if not match:
        return None
    payload, cid, expires, signature = match.groups()
    try:
        until = datetime.strptime(expires, "%Y%m%d").date()
    except ValueError:
        return None
    if not day < until <= day + timedelta(days=7) or not hmac.compare_digest(_token_sig(secret, payload), signature):
        return None
    return cid


def invite_target(B, token, now):
    root = B.get_global_data()
    cid = verify_invite(B.BOT_TOKEN, token, day_at(now))
    c = root.get("clans", {}).get(cid) if cid else None
    return c if isinstance(c, dict) and len(c.get("members", [])) < 15 else None


def _public_team(c, day):
    from kumar_clan_brand import badge, description
    return {"badge":badge(c),"description":description(c),"id": str(c.get("id")), "name": str(c.get("name", "Бригада"))[:32], "emoji": str(c.get("emoji", "🏴"))[:8],
            "member_count": len(c.get("members", [])), **_team_stats(c, day)}


def _board(root, day):
    rows = [_public_team(c, day) for c in root.get("clans", {}).values() if isinstance(c, dict) and c.get("members")]
    rows.sort(key=lambda c: (-c["week_score"], -c["score"], c["id"]))
    rank = 0
    prev = None
    for i, row in enumerate(rows):
        if row["week_score"] != prev:
            rank = i + 1
            prev = row["week_score"]
        row["rank"] = rank if row["week_score"] else None
    return rows


def _week_points(c, monday):
    start, end = monday.isoformat(), (monday + timedelta(days=6)).isoformat()
    return sum(_daily_score(rec) for key, rec in _live(c).get("days", {}).items() if start <= key <= end)


def settle_weekly(B, now):
    """Settle closed weeks exactly once inside the fenced memory snapshot.
    The included payout and marker are staged before any mutation; a failure
    in calculation cannot partially award a week. No background loop or DM.
    """
    day = day_at(now)
    current = week_at(day)
    first = week_at(START)
    root = B.get_global_data()
    ledger = root.get("live_awards_2027") or {}
    through = ledger.get("through")
    try:
        monday = date.fromisoformat(through) + timedelta(days=7) if through else first
    except (ValueError, TypeError):
        raise LiveError("Журнал недельных наград недоступен.")
    if monday >= current:
        return False
    # Stage affected economy records, clan trophy counters and ledger in
    # memory. Preserve identities of live dicts when applying staged values.
    weeks = copy.deepcopy(ledger.get("weeks") or {})
    staged_players = {}
    staged_clans = {}
    clans = root.get("clans", {})
    while monday < current:
        key = monday.isoformat()
        last = monday + timedelta(days=6)
        ranked = [(cid, c, _week_points(c, monday)) for cid, c in clans.items() if isinstance(c, dict)]
        ranked = sorted((r for r in ranked if r[2] > 0), key=lambda r: (-r[2], str(r[0])))
        place, previous = 0, None
        week_rows, candidates = [], {}
        for i, (cid, clan, points) in enumerate(ranked):
            if points != previous:
                place, previous = i+1, points
            if place not in WEEK_PRIZES:
                break
            amount, title = WEEK_PRIZES[place]
            # Winners based on real completed days; role diversity and unique
            # participant votes were already enforced at submission.
            counts = Counter()
            for d, rec in _live(clan).get("days", {}).items():
                if key <= d <= last.isoformat() and _daily_score(rec) >= 2:
                    counts.update(rec.get("votes", {}).keys())
            eligible = sorted(((u, n) for u, n in counts.items() if n >= MIN_PRIZE_DAYS),
                              key=lambda row: (-row[1], row[0]))[:MAX_TEAM_PRIZES]
            for uid, days in eligible:
                if not isinstance(root.get("economy", {}).get(uid), dict):
                    continue
                prev = candidates.get(uid)
                proposed = (place, amount, title, days, str(cid))
                if prev is None or place < prev[0]:
                    candidates[uid] = proposed
            # Clan trophy is separate from the existing clan rank / treasury.
            trophy = staged_clans.setdefault(str(cid), copy.deepcopy(_live(clan).get("award_trophies", {})))
            trophy[key] = {"place":place,"points":points}
            week_rows.append({"id":str(cid),"name":str(clan.get("name","Бригада"))[:32],"place":place,"points":points})
        from kumar_tx import credit
        amount_paid = 0
        recipients = 0
        for uid, (place, amount, title, days, cid) in candidates.items():
            current_econ = root["economy"][uid]
            e = staged_players.setdefault(uid, copy.deepcopy(current_econ))
            awards = e.setdefault("live_week_awards", {"count": 0, "history": {}})
            history = awards.setdefault("history", {})
            if key in history:
                continue
            before = int(e.get("balance", 0))
            new_amount = credit(e, amount, reason="KUMAR LIVE: награда недели", now=now)
            paid = max(0, new_amount - before)
            history[key] = {"week":key, "place":place, "title":title, "amount":paid, "days":days}
            awards["count"] = int(awards.get("count", 0)) + 1
            prev_best = awards.get("best")
            if not prev_best or place <= int(prev_best.get("place", 4)):
                awards["best"] = {"place":place, "title":title}
            # Best title and lifetime count remain; bounded recent details.
            for old in sorted(history)[:-52]:
                history.pop(old, None)
            amount_paid += paid
            recipients += 1
        weeks[key] = {"teams":week_rows, "recipients":recipients, "paid":amount_paid}
        through = key
        monday += timedelta(days=7)
    for old in sorted(weeks)[:-52]:
        weeks.pop(old, None)
    # No await or external side effect between wallet, title, trophies and
    # final settlement marker. The caller durably saves the entire snapshot.
    for uid, staged in staged_players.items():
        e = root["economy"][uid]
        e.clear();e.update(staged)
    for cid, trophies in staged_clans.items():
        c = clans[cid]
        # Lifetime number is capped by weekly records kept for a year.
        c.setdefault("live_2027", {"days": {}})["award_trophies"] = dict(sorted(trophies.items())[-52:])
    root["live_awards_2027"] = {"through":through, "weeks":weeks}
    return True


class WeeklySettler:
    def __init__(self):
        self.lock = asyncio.Lock()
        self.dirty = False

    async def ensure(self, B, now):
        async with self.lock:
            self.dirty = settle_weekly(B, now) or self.dirty
            if self.dirty:
                await B.save_memory_to_storage(force=True, reason="Kumar Live: награды недели")
                self.dirty = False


WEEKLY = WeeklySettler()


async def watch(B, can_run=lambda: True, sleep=asyncio.sleep):
    """Warm the daily story and close weeks at Warsaw midnight.
    The hourly sleep cap protects against clock adjustments. Both operations
    are constant-time no-ops outside a day/week change, with no user polling.
    """
    while can_run():
        now = B.now_local().timestamp()
        try:
            await WEEKLY.ensure(B, now)
            if can_run():
                await DIRECTOR.ensure(B, now)
        except Exception as exc:
            print(f"[Kumar Live watch] {type(exc).__name__}", flush=True)
            await sleep(60)
            continue
        target = end_at(day_at(now))
        await sleep(min(3600, max(1, target-B.now_local().timestamp())))


def title_for(econ):
    rank = ((econ.get("live_week_awards") or {}).get("best") or {}).get("place")
    return WEEK_PRIZES.get(rank, (0, ""))[1] if isinstance(rank, int) else ""


def _city(root):
    buildings = (root.get("evolution") or {}).get("buildings", {})
    return sum(1 for b in buildings.values() if isinstance(b, dict) and int(b.get("level", 0)) > 0)


def _personal(econ):
    return econ.get("live_2027") or {}

def _metric(root, day, *keys):
    stats = root.setdefault("live_metrics_2027", {})
    record = stats.setdefault(day.isoformat(), {})
    for key in keys:
        record[key] = int(record.get(key, 0)) + 1
    cutoff = (day - timedelta(days=KEEP_DAYS)).isoformat()
    for old in list(stats):
        if old < cutoff:
            stats.pop(old, None)


def _owner_stats(B, day, uid):
    try:
        # Owner/admin only; no individual player records in metrics.
        if not B.is_admin(uid):
            return None
    except (AttributeError, TypeError):
        return None
    records = B.get_global_data().get("live_metrics_2027", {})
    days = [(day - timedelta(days=i)).isoformat() for i in range(7)]
    fields = ("participants", "returning", "team_participants", "invite_joins")
    return {"today": {k: int(records.get(days[0], {}).get(k, 0)) for k in fields},
            "week": {k: sum(int(records.get(d, {}).get(k, 0)) for d in days) for k in fields}}



def chapter(root, day, branch=None):
    arc, title, scene, options = _episode(day)
    generated = (root.get("live_director_2027") or {}).get(day.isoformat(), {})
    options = list(options)
    if branch:
        # Retains the shared daily episode, but the winning project alters
        # the next playable option for that branch.
        index = TRACKS.index(branch)
        options[index] = "Развить: " + BRANCH_UPGRADES[branch][max(0,(day-START).days) % len(BRANCH_UPGRADES[branch])]
    elapsed = max(0, (day - START).days)
    return {"day": day.isoformat(), "number": elapsed % len(EPISODES) + 1, "season": elapsed // len(EPISODES) + 1, "arc": arc, "title": title,
            "scene": generated.get("scene") or scene, "source": generated.get("source", "script"),
            "choices": [{"id": t, "label": options[i], "track": TRACK_LABELS[t]} for i, t in enumerate(TRACKS)],
            "roles": [{"id": r, "label": title, "description": desc, "contract": _contract(day, r)[0]} for r, title, desc in ROLES]}


class Director:
    """One bounded, shared provider request per Warsaw day, only on demand.
    No chat history, usernames, Telegram data or clan names in the prompt.
    """
    def __init__(self, planner=None, territory=False):
        self.lock = asyncio.Lock()
        self.planner = planner
        self.territory = territory
        self.cache_key = "live_territory_director_2027" if territory else "live_director_2027"
        self.dirty = False

    async def ensure(self, B, now):
        day = day_at(now)
        key = day.isoformat()
        root = B.get_global_data()
        if key in (root.get(self.cache_key) or {}) and not self.dirty:
            return
        async with self.lock:
            root = B.get_global_data()
            if key in (root.get(self.cache_key) or {}):
                if self.dirty:
                    await B.save_memory_to_storage(force=True, reason="Kumar Live: новая глава")
                    self.dirty = False
                return
            arc, title, scene, options = _episode(day)
            if self.territory:
                from kumar_live_territory import briefing, STATE_KEY
                brief=briefing(root,day)
                title,scene=brief["title"],brief["scene"]
                arc="Битва бригад за вымышленный город"
                options=("крыша/влияние","владение зданием","сигнальная операция")
            rec = {"scene": scene, "source": "script"}
            # Never include names or identifiers. Only aggregate fictional game state.
            previous = (day - timedelta(days=1)).isoformat()
            teams = sum(1 for c in root.get("clans", {}).values() if isinstance(c, dict)
                        and _daily_score(_live(c).get("days", {}).get(previous)) >= 2)
            safe = json.dumps({"chapter": title, "arc": arc, "premise": scene, "choices": options,
                               "season": max(0, (day-START).days)//len(EPISODES)+1, "restored_buildings": _city(root) if not self.territory else 0, "teams_completed_yesterday": teams}, ensure_ascii=False)
            if self.territory:
                summary=json.loads(safe)
                world=root.get(STATE_KEY) or {}
                summary["controlled_buildings"]=len(world.get("controls",{}))
                summary["active_operations"]=len(world.get("operations",{}))
                safe=json.dumps(summary,ensure_ascii=False)
            try:
                planner = self.planner
                if planner is None:
                    from kumar_account_tools import ask_llm
                    planner = ask_llm
                raw = await asyncio.wait_for(planner(B, "Ты автор вымышленной социальной игры Kumar Live. "
                    "Напиши живую русскую сводку из 2–3 коротких предложений (60–350 символов) только по заданной сцене. "
                    "Не меняй игровые правила, не выдумывай реальные события или людей; не используй ссылки, команды, угрозы, азартные игры. "
                    'Ответ строго JSON: {"scene":"..."}', safe, max_chars=800), timeout=12)
                if isinstance(raw, str):
                    parsed = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.IGNORECASE))
                    value = parsed.get("scene") if isinstance(parsed, dict) else None
                    if isinstance(value, str) and 60 <= len(value.strip()) <= 350 and not re.search(r"https?://|<|>|[@\x00-\x1f]", value):
                        rec = {"scene": value.strip(), "source": "ai"}
            except Exception:
                pass  # deterministic editorial fallback; no repeated provider storm
            root = B.get_global_data()
            cache = root.setdefault(self.cache_key, {})
            cache[key] = rec
            for old in list(cache):
                if old < (day - timedelta(days=KEEP_DAYS)).isoformat():
                    cache.pop(old, None)
            self.dirty = True
            await B.save_memory_to_storage(force=True, reason="Kumar Live: новая глава")
            self.dirty = False


DIRECTOR = Director(territory=True)


def health(B, now, territory=True):
    """Public synthetic availability only. No account IDs/names or scores."""
    root = B.get_global_data()
    day = day_at(now).isoformat()
    record = (root.get("live_territory_director_2027" if territory else "live_director_2027") or {}).get(day)
    from kumar_live_don import record as don_record
    npc=don_record(root)
    don={"active":bool(npc),"decisions":int(npc.get("decisions",0)) if npc else 0,
         "ai_decisions":int(npc.get("ai_decisions",0)) if npc else 0,
         "source":(npc.get("history") or [{}])[-1].get("source","pending") if npc else "pending"}
    return {"ok": True, "build": "live-2027.4", "territory": "territory-2027.3", "don":don, "chapter": {"day": day,
            "source": record.get("source", "script") if record else "pending"},
            "last_week_settled": (root.get("live_awards_2027") or {}).get("through")}


def view(B, uid, econ, now, token=None, search=None):
    root = B.get_global_data()
    day = day_at(now)
    key = day.isoformat()
    c = _clan(B, uid, econ)
    archive = _personal(econ)
    rows = _board(root, day)
    invitation = invite_target(B, token, now) if token else None
    yesterday = (day - timedelta(days=1)).isoformat()
    prev_week = (week_at(day)-timedelta(days=7)).isoformat()
    past = (root.get("live_awards_2027") or {}).get("weeks", {}).get(prev_week)
    if past is not None:
        winners = [{"id":row["id"],"name":row["name"],"week_score":row["points"],"rank":row["place"]}
                   for row in past["teams"] if row["place"] == 1]
    else:
        previous_week_rows = _board(root, week_at(day)-timedelta(days=1))
        winners = [r for r in previous_week_rows if r["rank"] == 1]
    team = None
    if c:
        days = _live(c).get("days", {})
        today = days.get(key, {})
        team = {**_public_team(c, day), "treasury": int(c.get("balance", 0)), "clan_level": int(c.get("level", 1)),
                "today": _summary(today, key), "history": [_summary(days[d], d) for d in sorted(days, reverse=True) if d < key][:7],
                "rank": next((row["rank"] for row in rows if row["id"] == str(c.get("id"))), None),
                "last_week_champion": any(row["id"] == str(c.get("id")) for row in winners),
                "trophies": len(_live(c).get("award_trophies", {})),
                "can_edit_brand": uid == c.get("owner_id")}
        # Names are visible only to members of this existing game brigade.
        roster = []
        roles = c.get("roles") or {}
        votes = today.get("votes", {})
        for member in c.get("members", [])[:15]:
            try:
                name = str(B.resolve_user_display_name(str(member), with_prefix=False))[:64]
            except Exception:
                name = "Участник"
            role = "boss" if member == c.get("owner_id") else roles.get(str(member), "recruit")
            entry = {"name": name, "clan_badge": team["badge"], "me": member == uid, "role": role,
                     "participated": str(member) in votes,
                     "mission_role": votes.get(str(member), {}).get("role")}
            from kumar_identity import miniapp_presence
            seen = miniapp_presence(root.get("economy", {}).get(str(member), {}), self_view=member == uid)
            if seen is not None:
                entry["miniapp_seen_ts"] = seen
            roster.append(entry)
        team["roster"] = roster
        try:
            team["invite"] = "https://t.me/KNapasovich_bot?start=" + make_invite(B.BOT_TOKEN, c["id"], day)
        except (LiveError, KeyError):
            team["invite"] = None
    last = _live(c).get("days", {}).get(yesterday) if c else None
    branch = _winner(last) if _daily_score(last) else None
    previous_choice = (last.get("project") or {}).get(branch, _episode(day-timedelta(days=1))[3][TRACKS.index(branch)]) if branch else None
    awards = econ.get("live_week_awards") or {}
    award_history = awards.get("history") or {}
    public_map = rows[:12]
    if c and all(r["id"] != str(c.get("id")) for r in public_map):
        public_map += [r for r in rows if r["id"] == str(c.get("id"))][:1]
    query = search.strip().casefold()[:32] if isinstance(search, str) else ""
    candidates = [r for r in rows if r["member_count"] < 15 and (not query or query in r["name"].casefold())][:12] if c is None else []
    return {"chapter": chapter(root, day, branch), "ends_at": end_at(day), "week_ends_at": end_at(week_at(day) + timedelta(days=6)),
            "city_buildings": _city(root), "team": team, "personal": {
                "days": int(archive.get("days", 0)), "streak": int(archive.get("streak", 0)) if archive.get("day") in (key, yesterday) else 0,
                "today": archive.get("day") == key, "role": archive.get("role") if archive.get("day") == key else None,
                "track": archive.get("track") if archive.get("day") == key else None,
                "prize": award_history.get(prev_week), "title": title_for(econ),
                "award_count": int(awards.get("count", 0)),
            }, "branch": branch, "previous_choice": previous_choice, "map": public_map, "last_week": winners[:5],
            "invite": _public_team(invitation, day) if invitation and not c else None, "candidates": candidates,
            "directory": [r for r in rows if not query or query in r["name"].casefold()][:30], "search": query,
            "emblems": __import__("kumar_clan_brand").choices(),
            "admin_stats": _owner_stats(B, day, uid)}


def contribute(B, uid, econ, now, body):
    day = day_at(now)
    key = day.isoformat()
    if day < START or body.get("day") != key:
        raise LiveError("Глава сменилась. Обнови экран.")
    role, track = body.get("role"), body.get("track")
    if body.get("confirm") is not True or not isinstance(role, str) or role not in {r[0] for r in ROLES} or not isinstance(track, str) or track not in TRACKS:
        raise LiveError("Выбери роль и решение, затем подтверди участие.")
    previous = _personal(econ)
    if previous.get("day") == key:
        return "Твой выбор уже засчитан."
    contract = body.get("steps")
    _, expected = _contract(day, role)
    if not isinstance(contract, list) or contract != expected:
        raise LiveError("Порядок действий неверный. Подумай, что должно идти сначала, затем попробуй ещё раз.")
    return record_gameplay(B, uid, econ, now, role, track, body.get("clan_id"))


def record_gameplay(B, uid, econ, now, role, track, posted_clan):
    """Internal, already-verified operation record. No client can call this
    directly. Reuse the released one-person/one-day and prize accounting."""
    day = day_at(now)
    key = day.isoformat()
    if day < START or role not in {r[0] for r in ROLES} or track not in TRACKS:
        raise LiveError("Некорректная операция.")
    previous = _personal(econ)
    if previous.get("day") == key:
        return "Твой выбор уже засчитан."
    c = _clan(B, uid, econ)
    if (str(c.get("id")) if c else None) != posted_clan:
        raise LiveError("Состав бригады изменился. Обнови штаб.")
    entry = {"day": key, "role": role, "track": track,
             "days": int(previous.get("days", 0)) + 1,
             "streak": (int(previous.get("streak", 0)) + 1) if previous.get("day") == (day-timedelta(days=1)).isoformat() else 1}
    if c:
        # Membership, action and all progress are checked and mutated synchronously.
        st = c.setdefault("live_2027", {"days": {}})
        _prune(st, day)
        prior = st["days"].get((day-timedelta(days=1)).isoformat(), {})
        branch = _winner(prior) if _daily_score(prior) else None
        options = chapter(B.get_global_data(), day, branch)["choices"]
        rec = st["days"].setdefault(key, {"votes": {}, "project": {o["id"]: o["label"] for o in options}})
        votes = rec["votes"]
        if str(uid) in votes:
            raise LiveError("Твой голос уже записан в этой бригаде.")
        if len(votes) >= 30:
            raise LiveError("Лимит участия бригады на сегодня исчерпан.")
        votes[str(uid)] = {"role": role, "track": track}
    econ["live_2027"] = entry
    keys = ["participants"]
    if previous.get("days", 0):
        keys.append("returning")
    if c:
        keys.append("team_participants")
    _metric(B.get_global_data(), day, *keys)
    return "Решение принято! Новая глава откроется завтра."


def join(B, uid, econ, now, body):
    if body.get("confirm") is not True:
        raise LiveError("Подтверди вступление в бригаду.")
    c = invite_target(B, body.get("token"), now)
    if not c:
        raise LiveError("Приглашение истекло или бригада заполнена.")
    if econ.get("clan_id"):
        if _clan(B, uid, econ) is c:
            return "Ты уже в этой бригаде."
        raise LiveError("Сначала выйди из текущей бригады.")
    ok, msg = B.join_clan(uid, c["id"])
    if not ok:
        raise LiveError(msg)
    if not econ.get("live_invite_joined"):
        econ["live_invite_joined"] = True
        _metric(B.get_global_data(), day_at(now), "invite_joins")
    return "Ты в бригаде! Открой сегодняшнюю главу."
