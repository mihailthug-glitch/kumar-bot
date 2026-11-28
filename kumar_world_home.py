"""Kumar World: улучшение дома, интерьер, мебель, приватность, посещение, подозрительные покупки.

Правила:
- улучшение дома оплачивается напасами по той же кривой, что у улучшения здания города
  (E.stage_cost); деньги идут в казну через E._tre; идемпотентность через transaction_id;
- мебель — это предметы kw_furn_* из инвентаря; установка списывает предмет из инвентаря
  и добавляет его в интерьер дома (лимит MAX_FURNITURE);
- приватность: "all" (посещать может любой) или "nobody" (только владелец).
  Список друзей в Kumar World пока не реализован, поэтому режима «друзья» нет;
- посещение только для чтения: никаких списаний и изменений казны.
"""
from __future__ import annotations

import kumar_evolution as E
import kumar_world as KW
import kumar_world_economy as KWE
from kumar_tx import debit, TxError

HOME_MAX_LEVEL = 5
MAX_FURNITURE = 12
PRIVACY = ("all", "friends", "nobody")
MAX_FRIENDS = 50
SUSPICIOUS_WINDOW = 60          # секунд
SUSPICIOUS_BURST = 5            # покупок за окно, после которых операции помечаются



class HomeError(ValueError):
    pass


def _home_state(root: dict, uid) -> dict:
    w = KW._root(root)
    w.setdefault("home_meta", {})          # str(uid) -> level/privacy/interior/furniture_positions
    meta = w["home_meta"].setdefault(KW._key(uid), {"level": 1, "privacy": "all", "interior": []})
    meta.setdefault("furniture_positions", [])  # миграция старых домов без изменения схемы БД
    return meta


def _owned_place(root: dict, uid) -> str:
    place = KW._root(root)["homes"].get(KW._key(uid))
    if not place:
        raise HomeError("У тебя ещё нет дома.")
    return place


def _take_item(root: dict, uid, item: str) -> None:
    bag = KW._root(root)["inventory"].get(KW._key(uid), {})
    if bag.get(item, 0) < 1:
        raise HomeError("Этого предмета нет в инвентаре.")
    bag[item] -= 1
    if bag[item] == 0:
        del bag[item]



def _room_layout(interior: list[str], level: int, positions: list[dict] | None = None) -> dict:
    """Стабильная схема комнаты для отрисовки на клиенте; старые сохранения не меняются."""
    slots = (
        (22, 28), (50, 24), (78, 28), (22, 68), (50, 72), (78, 68),
        (36, 48), (64, 48), (14, 48), (86, 48), (38, 84), (62, 84),
    )
    furniture = []
    # Positions are saved per slot. Old homes receive deterministic default positions.
    positions = positions or []
    for index, item_id in enumerate(list(interior)[:MAX_FURNITURE]):
        item = KW.WORLD_ITEMS.get(item_id)
        if not item or not item_id.startswith("kw_furn_"):
            continue
        x, y = slots[index % len(slots)]
        rotation = (index % 4) * 90
        if positions and index < len(positions) and isinstance(positions[index], dict):
            pos = positions[index]
            x = max(8, min(92, int(pos.get("x", x))))
            y = max(8, min(92, int(pos.get("y", y))))
            rotation = int(pos.get("rotation", rotation)) % 360
        furniture.append({"index": index, "id": item_id, "title": item["title"], "x": x, "y": y,
                          "rotation": rotation})
    return {"width": 100, "height": 100, "level": max(1, min(HOME_MAX_LEVEL, int(level or 1))),
            "furniture": furniture, "capacity": MAX_FURNITURE}


def _saved_room(meta: dict) -> dict:
    return _room_layout(meta.get("interior", []), meta.get("level", 1),
                         meta.get("furniture_positions", []))

def upgrade_home(root: dict, st: dict, econ: dict, uid, tx_id: str, now: float) -> dict:
    tx_id = KWE._check_tx(root, tx_id)
    if KWE._seen(root, tx_id, uid, "home_upgrade"):
        return {"duplicate": True}
    place = _owned_place(root, uid)
    b = st["buildings"][place]
    if int(b.get("level", 0)) <= 0 or b.get("disabled"):
        raise HomeError("Здание сейчас закрыто: улучшить дом нельзя.")
    meta = _home_state(root, uid)
    if meta["level"] >= HOME_MAX_LEVEL:
        raise HomeError("Дом уже максимального уровня.")
    price = E.stage_cost(place, meta["level"], E.cost_mult(st, place))
    try:
        debit(econ, price, reason=f"Kumar World: улучшение дома {place}", now=now)
    except TxError as e:
        raise HomeError(str(e)) from e
    meta["level"] += 1
    E._tre(st, now, price, f"Kumar World: улучшение дома {place}")
    KWE._record(root, tx_id, now, "home_upgrade", uid, place=place, price=price)
    return {"level": meta["level"], "price": price}


def place_furniture(root: dict, uid, item: str, tx_id: str, now: float) -> dict:
    tx_id = KWE._check_tx(root, tx_id)
    if KWE._seen(root, tx_id, uid, "furniture_place"):
        return {"duplicate": True}
    _owned_place(root, uid)
    if item not in KW.WORLD_ITEMS or not item.startswith("kw_furn_"):
        raise HomeError("Это не мебель.")
    meta = _home_state(root, uid)
    if len(meta["interior"]) >= MAX_FURNITURE:
        raise HomeError("В доме уже нет места для мебели.")
    _take_item(root, uid, item)
    meta["interior"].append(item)
    # Preserve the old deterministic slot for newly installed furniture.
    meta.setdefault("furniture_positions", []).append({})
    KWE._record(root, tx_id, now, "furniture_place", uid, item=item, price=0)
    return {"interior": list(meta["interior"])}


def set_privacy(root: dict, uid, privacy: str) -> str:
    if privacy not in PRIVACY:
        raise HomeError("Такой настройки приватности нет.")
    _owned_place(root, uid)
    _home_state(root, uid)["privacy"] = privacy
    return privacy


def move_furniture(root: dict, uid, index: int, x: int, y: int, rotation: int | None = None) -> dict:
    """Сохраняет положение предмета в собственном доме. Индекс — слот в interior."""
    _owned_place(root, uid)
    meta = _home_state(root, uid)
    if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(meta["interior"]):
        raise HomeError("Предмет мебели не найден.")
    if not str(meta["interior"][index]).startswith("kw_furn_"):
        raise HomeError("Этот объект нельзя перемещать.")
    try:
        x, y = int(x), int(y)
        rotation = int(rotation if rotation is not None else 0) % 360
    except (TypeError, ValueError):
        raise HomeError("Неверные координаты мебели.")
    if not (8 <= x <= 92 and 8 <= y <= 92):
        raise HomeError("Нельзя поставить мебель за пределами комнаты.")
    positions = meta.setdefault("furniture_positions", [])
    while len(positions) < len(meta["interior"]):
        positions.append({})
    positions[index] = {"x": x, "y": y, "rotation": rotation}
    return {"room": _saved_room(meta)}


def _friends(root: dict, uid) -> set:
    return set(KW._root(root).setdefault("friends", {}).get(KW._key(uid), []))


def is_friend(root: dict, a, b) -> bool:
    return KW._key(b) in _friends(root, a)


def add_friend(root: dict, uid, other) -> None:
    """Дружба взаимная и сразу: оба игрока должны уже быть в Kumar World."""
    w = KW._root(root)
    if KW._key(uid) == KW._key(other):
        raise HomeError("Нельзя добавить в друзья себя.")
    if KW._key(other) not in w["chars"]:
        raise HomeError("Этот игрок ещё не заходил в Kumar World.")
    mine, theirs = _friends(root, uid), _friends(root, other)
    if len(mine) >= MAX_FRIENDS or len(theirs) >= MAX_FRIENDS:
        raise HomeError("Список друзей полон.")
    w["friends"] = w.get("friends", {})
    w["friends"][KW._key(uid)] = sorted(mine | {KW._key(other)})
    w["friends"][KW._key(other)] = sorted(theirs | {KW._key(uid)})


def remove_friend(root: dict, uid, other) -> None:
    w = KW._root(root)
    w.setdefault("friends", {})
    for a, b in ((uid, other), (other, uid)):
        w["friends"][KW._key(a)] = sorted(_friends(root, a) - {KW._key(b)})


def visit_home(root: dict, st: dict, visitor, owner) -> dict:
    """Только чтение. Возвращает интерьер, если дом открыт и приватность это позволяет."""
    place = KW._root(root)["homes"].get(KW._key(owner))
    if not place:
        raise HomeError("У этого игрока нет дома.")
    b = st["buildings"][place]
    if int(b.get("level", 0)) <= 0 or b.get("disabled"):
        raise HomeError("Дом сейчас недоступен: здание закрыто.")
    meta = _home_state(root, owner)
    is_owner = KW._key(visitor) == KW._key(owner)
    if not is_owner and meta["privacy"] == "nobody":
        raise HomeError("Владелец закрыл дом для гостей.")
    if not is_owner and meta["privacy"] == "friends" and not is_friend(root, owner, visitor):
        raise HomeError("Дом открыт только для друзей владельца.")
    return {"place": place, "level": meta["level"], "interior": list(meta["interior"]),
            "owner_is_me": is_owner, "owner_uid": KW._key(owner),
            "room": _saved_room(meta)}


def home_view(root: dict, uid) -> dict | None:
    if KW._key(uid) not in KW._root(root)["homes"]:
        return None
    meta = _home_state(root, uid)
    return {"level": meta["level"], "max_level": HOME_MAX_LEVEL, "privacy": meta["privacy"],
            "interior": [{"id": i, "title": KW.WORLD_ITEMS[i]["title"]} for i in meta["interior"]
                         if i in KW.WORLD_ITEMS],
            "room": _saved_room(meta)}


def suspicious(root: dict, now: float) -> list[dict]:
    """Для админ-панели: игроки с серией покупок за короткое время. Ничего не блокирует само."""
    hist = KWE._state(root)["history"]
    recent: dict[str, int] = {}
    for h in hist:
        if h.get("kind") in ("item_buy", "home_buy", "home_upgrade") and now - h["ts"] <= SUSPICIOUS_WINDOW:
            recent[h["uid"]] = recent.get(h["uid"], 0) + 1
    return [{"uid": uid, "purchases_in_window": n, "window_s": SUSPICIOUS_WINDOW}
            for uid, n in sorted(recent.items()) if n >= SUSPICIOUS_BURST]
