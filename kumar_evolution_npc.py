"""Kumar Evolution, этап 6: жители города.

Данные (кто, где живёт и работает, расписание, реплики) лежат здесь и проверяются тестами.
Перемещение и отрисовку делает клиент по локальным часам устройства: это чисто визуальная
часть, на экономику она не влияет. Жители не дают напасов и не меняют состояние города.
"""
from __future__ import annotations

from kumar_evolution import CATALOG, MAX_LEVEL

# Фазы суток по локальному времени устройства
PHASES = ("morning", "day", "evening", "night")


def phase_of(hour: int) -> str:
    h = int(hour) % 24
    if 6 <= h < 11:
        return "morning"
    if 11 <= h < 17:
        return "day"
    if 17 <= h < 21:
        return "evening"
    return "night"


# Расписание: (начало, конец, место). Место — id здания или 'home' / 'work'.
# Интервалы [начало, конец), переходят через полночь при начало > конец.
NPCS: list[dict] = [
    {"id": "stepan", "name": "Степан", "emoji": "👨‍💼", "profession": "Банкир",
     "home": "house", "work": "bank", "min_level": 1,
     "schedule": [(9, 18, "work"), (18, 21, "park"), (21, 9, "home")],
     "lines": {
         "morning": ["Доброе утро! Сегодня в банке наверняка будет очередь."],
         "day": ["Кредит на восстановление — это разумно. Главное — вовремя вернуть."],
         "evening": ["Ну что, инвесторы, как ваши доли?"],
         "night": ["Не спится. Считаю, сколько напасов город уже вернул."],
     }},
    {"id": "lena", "name": "Лена", "emoji": "👩‍🏫", "profession": "Учительница",
     "home": "cottages", "work": "school", "min_level": 1,
     "schedule": [(8, 15, "work"), (15, 18, "park"), (18, 8, "home")],
     "lines": {
         "morning": ["Школа снова открыта! Спасибо всем, кто помог её восстановить."],
         "day": ["Дети спрашивают, когда откроется библиотека. Скоро!"],
         "evening": ["Прогулка по парку — лучший способ закончить день."],
         "night": ["Тетради проверены. Спокойной ночи, город."],
     }},
    {"id": "rustam", "name": "Рустам", "emoji": "🧑‍✈️", "profession": "Почтальон",
     "home": "house", "work": "post", "min_level": 1,
     "schedule": [(8, 17, "work"), (17, 19, "restaurant"), (19, 8, "home")],
     "lines": {
         "morning": ["Сегодня у меня целая гора писем. Не теряйтесь!"],
         "day": ["Письмо в каждый дом — моя работа. Почти каждый."],
         "evening": ["Обед в ресторане после смены — святое дело."],
         "night": ["Завтра снова в путь по адресам."],
     }},
    {"id": "artem", "name": "Артём", "emoji": "👮", "profession": "Полицейский",
     "home": "house", "work": "police", "min_level": 2,
     "schedule": [(8, 20, "work"), (20, 22, "park"), (22, 8, "home")],
     "lines": {
         "morning": ["Патруль на связи. Улицы спокойные."],
         "day": ["Порядок в городе — это тоже восстановление."],
         "evening": ["Вечерний обход. Сверкаем фонариком по подворотням."],
         "night": ["Ночью город тихий. Спокойной ночи, горожане."],
     }},
    {"id": "olga", "name": "Ольга", "emoji": "👩‍⚕️", "profession": "Врач",
     "home": "complex", "work": "hospital", "min_level": 3,
     "schedule": [(7, 16, "work"), (16, 19, "bakery"), (19, 7, "home")],
     "lines": {
         "morning": ["Больница работает. Заходите, если что-то болит."],
         "day": ["Здоровье города — это здоровье каждого жителя."],
         "evening": ["Хлеб из пекарни — лучшее лекарство после смены."],
         "night": ["Дежурный телефон никогда не молчит. Спокойной ночи."],
     }},
    {"id": "vasya", "name": "Дядя Вася", "emoji": "👨‍🍳", "profession": "Пекарь",
     "home": "house", "work": "bakery", "min_level": 1,
     "schedule": [(5, 13, "work"), (13, 18, "park"), (18, 5, "home")],
     "lines": {
         "morning": ["Свежий хлеб! Первая партия уже в печи."],
         "day": ["В парке тоже нужен покой. Посидите, отдохните."],
         "evening": ["Завтра снова встаю в пять утра. Ничего, привык."],
         "night": ["Тесто уже подходит. Спокойной ночи."],
     }},
    {"id": "misha", "name": "Миша", "emoji": "🧑", "profession": "Житель",
     "home": "house", "work": "stadium", "min_level": 2,
     "schedule": [(10, 12, "supermarket"), (12, 14, "park"), (14, 20, "sports"), (20, 10, "home")],
     "lines": {
         "morning": ["В магазин за хлебом. Ой, а хлеб уже закончился у Васи?"],
         "day": ["Помню, каким разрушенным был этот город. Посмотри, каким он стал!"],
         "evening": ["В спорт-центре сегодня аншлаг."],
         "night": ["Окна светятся — значит, город живёт."],
     }},
    {"id": "anya", "name": "Аня", "emoji": "🧑‍🎓", "profession": "Студентка",
     "home": "complex", "work": "university", "min_level": 4,
     "schedule": [(9, 14, "work"), (14, 17, "theatre"), (17, 22, "restaurant"), (22, 9, "home")],
     "lines": {
         "morning": ["Первая пара! Университет снова открыт."],
         "day": ["Вечером иду в театр. Там наконец новая постановка."],
         "evening": ["Ресторан на углу — лучшее место, чтобы встретить друзей."],
         "night": ["Город стал совсем другим. Я даже хочу тут остаться."],
     }},
]

GENERIC_BY_LEVEL = [
    (1, "Помню, каким разрушенным был этот город. Посмотри, каким он стал!"),
    (5, "Город стал совсем другим! Вот что значит вместе."),
    (MAX_LEVEL, "Легендарный город. Мы его построили сами."),
]


def _in_range(hour: int, start: int, end: int) -> bool:
    h = hour % 24
    if start < end:
        return start <= h < end
    return h >= start or h < end


def location_at(npc: dict, hour: int) -> str:
    """Где в этот час находится житель: id здания ('home'/'work' раскрываются в дома/работу)."""
    for start, end, loc in npc["schedule"]:
        if _in_range(hour, start, end):
            if loc == "home":
                return npc["home"]
            if loc == "work":
                return npc["work"]
            return loc
    return npc["home"]


def is_visible(npc: dict, city_level: int) -> bool:
    """На низких уровнях жителей мало: житель появляется с min_level."""
    return city_level >= npc["min_level"]


def dialogue(npc: dict, hour: int, city_level: int, tick: int = 0) -> str:
    """Реплика жителя. Зависит от времени суток, уровня города и «тика» (меняется со временем)."""
    pool = list(npc["lines"][phase_of(hour)])
    for min_lvl, line in GENERIC_BY_LEVEL:
        if city_level >= min_lvl:
            pool.append(line)
    return pool[tick % len(pool)]


def visible_ids(city_level: int) -> list[str]:
    return [n["id"] for n in NPCS if is_visible(n, city_level)]


def catalog() -> list[dict]:
    """Данные для клиента: расписание и реплики. Без внутренних полей."""
    out = []
    for n in NPCS:
        out.append({
            "id": n["id"], "name": n["name"], "emoji": n["emoji"], "profession": n["profession"],
            "home": n["home"], "work": n["work"], "min_level": n["min_level"],
            "schedule": [[s, e, loc] for s, e, loc in n["schedule"]],
            "lines": n["lines"],
        })
    return out
