"""Kumar World, этап 1: игровой модуль внутри Kumar Mini App.

Что делает модуль:
- персонаж игрока в общем мире (аватар и текущее место);
- перемещение между открытыми зданиями Кумаргорода (сервер проверяет место и кулдаун);
- присутствие других игроков на карте и лента мира.

Чего модуль НЕ делает: не списывает и не начисляет напасы, не меняет казну, здания,
уровни и прогресс Кумаргорода. Город и экономика остаются источником истины.

Авторизация не своя: проверка initData выполняется в диспетчере kumar_webapp.dispatch,
сюда приходит уже подтверждённый uid. Состояние лежит в общем корне данных под ключом
"kumar_world", рядом с "evolution", поэтому переезжает вместе с остальным прогрессом.

Модуль намеренно не импортирует aiogram, экономику и город: вызывающий код передаёт
уже отфильтрованные открытые места, что делает логику проверяемой без зависимостей.
"""
from __future__ import annotations

import math

AVATARS = ("🧑", "🧔", "👩", "🧕", "👱", "🧓")
MOVE_COOLDOWN = 5           # секунд между переходами пешком
BIKE_COOLDOWN = 2           # с велосипедом (kw_bike в инвентаре) переходы быстрее
PRESENCE_TTL = 15 * 60      # игрок считается «на карте», если был активен за последние 15 минут
FEED_KEEP = 30              # сколько событий хранить
FEED_SHOW = 10              # сколько показывать в ленте
PLAYERS_SHOW = 50           # максимум других игроков в списке присутствия
DEFAULT_PLACE = "park"

# Предметы Kumar World. Это отдельный каталог: общий магазин игры (SHOP_ITEMS) не трогаем.
WORLD_ITEMS = {
    "kw_map": {"title": "🗺 Карта района"},
    "kw_key": {"title": "🔑 Ключ от подъезда"},
    "kw_bike": {"title": "🚲 Велосипед"},
    "kw_lantern": {"title": "🏮 Зимний фонарь"},   # награда за событие, не продаётся
    "kw_furn_sofa": {"title": "🛋 Диван"},
    "kw_furn_lamp": {"title": "💡 Торшер"},
}
MAX_SLOTS = 20              # максимум разных предметов в инвентаре
MAX_QTY = 10                # максимум штук одного предмета за одну выдачу


class WorldError(ValueError):
    pass


def _root(root: dict) -> dict:
    w = root.setdefault("kumar_world", {})
    w.setdefault("chars", {})
    w.setdefault("feed", [])
    w.setdefault("inventory", {})   # str(uid) -> {item_id: qty}
    w.setdefault("homes", {})       # str(uid) -> place_id
    w.setdefault("visits", {})      # str(uid) -> {place_id: {"n": int, "last": ts}} — для заданий
    w.setdefault("claimed", {})     # str(uid) -> [reward_id] — однократные награды
    return w


def _key(uid) -> str:
    return str(int(uid))


def _open(places: dict) -> dict:
    """Места, куда можно прийти. Вызывающий код уже отбросил разрушенные здания."""
    return places


def ensure_char(root: dict, uid, places: dict, now: float) -> bool:
    """Создаёт персонажа при первом входе. Возвращает True, если создан."""
    w = _root(root)
    key = _key(uid)
    ch = w["chars"].get(key)
    if ch is None:
        opened = _open(places)
        if not opened:
            start = None
        elif DEFAULT_PLACE in opened:
            start = DEFAULT_PLACE
        else:
            start = sorted(opened)[0]
        w["chars"][key] = {"avatar": AVATARS[0], "place": start, "last_move": 0.0, "seen": now, "health": 100}
        return True
    ch.setdefault("health", 100)
    ch["seen"] = now
    return False


def _char(root: dict, uid) -> dict:
    ch = _root(root)["chars"].get(_key(uid))
    if ch is None:
        raise WorldError("Сначала открой Kumar World.")
    return ch


def cooldown_for(root: dict, uid) -> int:
    """Транспорт: велосипед в инвентаре сокращает кулдаун перехода."""
    bag = _root(root)["inventory"].get(_key(uid), {})
    return BIKE_COOLDOWN if bag.get("kw_bike", 0) > 0 else MOVE_COOLDOWN


def move(root: dict, uid, place: str, places: dict, now: float, titles: dict) -> dict:
    """Перемещает персонажа в открытое здание. Все проверки здесь, на сервере."""
    ch = _char(root, uid)
    place = str(place or "")
    if place not in _open(places):
        raise WorldError("Туда не добраться: здание закрыто или разрушено.")
    if place == ch["place"]:
        raise WorldError("Ты уже здесь.")
    left = cooldown_for(root, uid) - (now - float(ch.get("last_move") or 0.0))
    if left > 0:
        raise WorldError(f"Подожди {math.ceil(left)} сек. перед следующим шагом.")
    ch["place"] = place
    ch["last_move"] = now
    ch["seen"] = now
    feed = _root(root)["feed"]
    feed.append({"ts": now, "uid": _key(uid), "place": place})
    v = _root(root)["visits"].setdefault(_key(uid), {}).setdefault(place, {"n": 0, "last": 0.0})
    v["n"] += 1
    v["last"] = now
    del feed[:-FEED_KEEP]
    return ch


def grant_item(root: dict, uid, item: str, qty: int = 1) -> dict:
    """Выдача предмета. Вызывается только из серверного кода (админ/события), не из запроса игрока."""
    if item not in WORLD_ITEMS:
        raise WorldError("Такого предмета нет.")
    if not isinstance(qty, int) or isinstance(qty, bool) or not 1 <= qty <= MAX_QTY:
        raise WorldError("Количество вне допустимых границ.")
    bag = _root(root)["inventory"].setdefault(_key(uid), {})
    if item not in bag and len(bag) >= MAX_SLOTS:
        raise WorldError("Инвентарь полон.")
    bag[item] = bag.get(item, 0) + qty
    return dict(bag)


def grant_home(root: dict, uid, place: str, places: dict) -> str:
    """Выдача дома: один на игрока, одно здание — один дом. Только серверная выдача."""
    w = _root(root)
    place = str(place or "")
    if place not in _open(places):
        raise WorldError("Здание закрыто или разрушено.")
    if _key(uid) in w["homes"]:
        raise WorldError("У игрока уже есть дом.")
    if place in w["homes"].values():
        raise WorldError("Это место уже занято другим домом.")
    w["homes"][_key(uid)] = place
    return place


def set_avatar(root: dict, uid, avatar: str, now: float) -> dict:
    if avatar not in AVATARS:
        raise WorldError("Такого аватара нет.")
    ch = _char(root, uid)
    ch["avatar"] = avatar
    ch["seen"] = now
    return ch


def view(root: dict, places: dict, titles: dict, uid, now: float, name_of, prices: dict | None = None) -> dict:
    """Снимок мира для одного игрока. name_of(uid) -> отображаемое имя.
    prices: {"items": {id: цена}, "homes": {place_id: цена}} — только для показа, цены считает экономика."""
    prices = prices or {"items": {}, "homes": {}}
    w = _root(root)
    opened = _open(places)
    taken = set(w["homes"].values())
    me_key = _key(uid)
    me = w["chars"].get(me_key)
    cooldown = 0
    if me is not None:
        cooldown = max(0, math.ceil(cooldown_for(root, uid) - (now - float(me.get("last_move") or 0.0))))

    present: dict[str, int] = {pid: 0 for pid in opened}
    players = []
    for key, ch in w["chars"].items():
        if now - float(ch.get("seen") or 0.0) > PRESENCE_TTL:
            continue
        place = ch.get("place")
        if place not in opened:
            continue
        present[place] += 1
        if key == me_key or len(players) >= PLAYERS_SHOW:
            continue
        players.append({
            "uid": int(key),
            "name": name_of(int(key)),
            "avatar": ch.get("avatar", AVATARS[0]),
            "place": place,
            "place_title": titles.get(place, place),
        })

    places_view = [
        {
            "id": pid,
            "title": titles.get(pid, pid),
            "level": int(b.get("level", 0)),
            # Static map coordinates are safe to expose; the server still validates interaction range.
            "x": float(b.get("x", 0)),
            "y": float(b.get("y", 0)),
            "present": present.get(pid, 0),
            "here": bool(me) and me.get("place") == pid,
            "home_price": prices["homes"].get(pid) if pid not in taken else None,
        }
        for pid, b in sorted(opened.items(), key=lambda kv: titles.get(kv[0], kv[0]))
    ]

    feed = []
    for ev in reversed(w["feed"][-FEED_SHOW:]):
        if ev["place"] not in opened:
            continue
        feed.append({
            "name": name_of(int(ev["uid"])),
            "place_title": titles.get(ev["place"], ev["place"]),
            "ts": ev["ts"],
        })

    bag = w["inventory"].get(me_key, {})
    inventory = [
        {"id": item, "title": WORLD_ITEMS[item]["title"], "qty": qty}
        for item, qty in sorted(bag.items()) if item in WORLD_ITEMS and qty > 0
    ]
    home_place = w["homes"].get(me_key)
    home = None
    if home_place in opened:
        home = {"place": home_place, "title": titles.get(home_place, home_place)}

    return {
        "inventory": inventory,
        "home": home,
        "shop": [{"id": i, "title": WORLD_ITEMS[i]["title"], "price": prices["items"][i]}
                 for i in sorted(prices["items"]) if i in WORLD_ITEMS],
        "history": [h for h in reversed(w.get("history", [])) if h.get("uid") == me_key][:10],
        "bank_funds": int(w.get("bank_accounts", {}).get(me_key, 0)),
        "me": {
            "uid": int(uid),
            "avatar": me["avatar"] if me else AVATARS[0],
            "place": me.get("place") if me else None,
            "place_title": titles.get(me.get("place"), "") if me else "",
            "health": max(0, min(100, int(me.get("health", 100)))) if me else 100,
        },
        "avatars": list(AVATARS),
        "cooldown": cooldown,
        "places": places_view,
        "players": players,
        "feed": feed,
    }


def save_pos(root: dict, uid, x: float, y: float, zone: str | None) -> bool:
    """Последняя безопасная позиция. Зона (здание) становится местом персонажа, если она есть."""
    ch = _root(root)["chars"].get(_key(uid))
    if ch is None:
        return False
    ch["pos"] = [round(float(x), 1), round(float(y), 1)]
    if zone:
        ch["place"] = zone
    return True


def set_place(root: dict, uid, zone) -> None:
    """Место для списка присутствия. Меняется только в памяти: запись делает общее сохранение."""
    if not zone:
        return
    ch = _root(root)["chars"].get(_key(uid))
    if ch is not None:
        ch["place"] = zone


def load_pos(root: dict, uid):
    """Сохранённая позиция (x, y) или None. Проверку проходимости делает сервер при подключении."""
    ch = _root(root)["chars"].get(_key(uid))
    pos = ch.get("pos") if ch else None
    if (isinstance(pos, list) and len(pos) == 2
            and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in pos)):
        return float(pos[0]), float(pos[1])
    return None
