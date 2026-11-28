"""Kumar World: награды за задания и события.

Правила:
- выполнение проверяет сервер по собственным данным (визиты в здания, текущее место, окно события);
- каждая награда получается один раз на игрока (root["kumar_world"]["claimed"]);
- повтор запроса с тем же transaction_id ничего не выдаёт;
- награды НЕ меняют казну Кумаргорода: напасы зачисляются игроку, казна не трогается;
- проверки делаются ДО зачисления, поэтому при отказе ничего не меняется.

Значения наград ПРЕДВАРИТЕЛЬНЫЕ и требуют подтверждения владельца экономики.
"""
from __future__ import annotations

from datetime import datetime, timezone

import kumar_world as KW
import kumar_world_economy as KWE
from kumar_tx import credit

# Задания: условие — N визитов в здание (учёт в KW.move).
QUESTS = {
    "kw_q_bank3": {"title": "🏦 Три визита в банк", "place": "bank", "count": 3,
                   "napas": 500, "items": {"kw_map": 1}},
    "kw_q_park5": {"title": "🌳 Пять прогулок в парке", "place": "park", "count": 5,
                   "napas": 300, "items": {"kw_key": 1}},
}

# События: ограниченное окно по датам, участие = находиться в месте события во время claim.
WORLD_EVENTS = {
    "kw_ev_winter": {"title": "❄ Зимний фонарь", "place": "park",
                     "start": "2026-12-01", "end": "2026-12-31",
                     "items": {"kw_lantern": 1}, "napas": 0},
}
KEEP_HISTORY_CLAIMS = 1000


class RewardError(ValueError):
    pass


def _window(ev: dict) -> tuple[float, float]:
    start = datetime.fromisoformat(ev["start"]).replace(tzinfo=timezone.utc).timestamp()
    end = datetime.fromisoformat(ev["end"]).replace(hour=23, minute=59, second=59,
                                                    tzinfo=timezone.utc).timestamp()
    return start, end


def _claimed(root: dict, uid, reward_id: str) -> bool:
    return reward_id in KW._root(root)["claimed"].get(KW._key(uid), [])


def _mark_claimed(root: dict, uid, reward_id: str) -> None:
    lst = KW._root(root)["claimed"].setdefault(KW._key(uid), [])
    lst.append(reward_id)
    del lst[:-KEEP_HISTORY_CLAIMS]


def _check_items_capacity(root: dict, uid, items: dict) -> None:
    bag = KW._root(root)["inventory"].get(KW._key(uid), {})
    new_kinds = [i for i in items if i not in bag]
    if len(bag) + len(new_kinds) > KW.MAX_SLOTS:
        raise RewardError("Инвентарь полон: освободи место, чтобы получить награду.")


def _pay_out(root: dict, econ: dict, uid, reward_id: str, items: dict, napas: int, now: float) -> None:
    for item, qty in items.items():
        KW.grant_item(root, uid, item, qty)
    if napas:
        credit(econ, napas, reason=f"Kumar World: награда {reward_id}", now=now)
    _mark_claimed(root, uid, reward_id)


def claim_quest(root: dict, econ: dict, uid, quest_id: str, tx_id: str, now: float) -> dict:
    tx_id = KWE._check_tx(root, tx_id)
    if KWE._seen(root, tx_id, uid, "quest_reward"):
        return {"duplicate": True}
    q = QUESTS.get(quest_id)
    if q is None:
        raise RewardError("Такого задания нет.")
    if _claimed(root, uid, quest_id):
        raise RewardError("Награда за это задание уже получена.")
    v = KW._root(root)["visits"].get(KW._key(uid), {}).get(q["place"], {"n": 0})
    if v.get("n", 0) < q["count"]:
        raise RewardError(f"Задание не выполнено: {v.get('n', 0)} из {q['count']}.")
    _check_items_capacity(root, uid, q["items"])
    _pay_out(root, econ, uid, quest_id, q["items"], q["napas"], now)
    KWE._record(root, tx_id, now, "quest_reward", uid, reward=quest_id, napas=q["napas"])
    return {"reward": quest_id, "napas": q["napas"], "items": q["items"]}


def claim_event(root: dict, econ: dict, uid, event_id: str, tx_id: str, now: float,
                current_place: str | None) -> dict:
    tx_id = KWE._check_tx(root, tx_id)
    if KWE._seen(root, tx_id, uid, "event_reward"):
        return {"duplicate": True}
    ev = WORLD_EVENTS.get(event_id)
    if ev is None:
        raise RewardError("Такого события нет.")
    start, end = _window(ev)
    if not start <= now <= end:
        raise RewardError("Событие сейчас не идёт.")
    if current_place != ev["place"]:
        raise RewardError("Чтобы получить награду, будь в месте события.")
    if _claimed(root, uid, event_id):
        raise RewardError("Награда за это событие уже получена.")
    _check_items_capacity(root, uid, ev["items"])
    _pay_out(root, econ, uid, event_id, ev["items"], ev["napas"], now)
    KWE._record(root, tx_id, now, "event_reward", uid, reward=event_id, napas=ev["napas"])
    return {"reward": event_id, "items": ev["items"]}


def quests_view(root: dict, uid, now: float) -> dict:
    visits = KW._root(root)["visits"].get(KW._key(uid), {})
    quests = []
    for qid, q in QUESTS.items():
        n = visits.get(q["place"], {}).get("n", 0)
        quests.append({"id": qid, "title": q["title"], "progress": min(n, q["count"]),
                       "goal": q["count"], "done": _claimed(root, uid, qid),
                       "ready": n >= q["count"] and not _claimed(root, uid, qid)})
    events = []
    for eid, ev in WORLD_EVENTS.items():
        start, end = _window(ev)
        events.append({"id": eid, "title": ev["title"], "place": ev["place"],
                       "active": start <= now <= end, "done": _claimed(root, uid, eid)})
    return {"quests": quests, "events": events}


def economy_report(root: dict, uid=None) -> dict:
    """Для админ-панели: счётчики источников предметов и напасов, опционально по игроку."""
    hist = KWE._state(root)["history"]
    rows = [h for h in hist if uid is None or h.get("uid") == KW._key(uid)]
    by_kind: dict[str, int] = {}
    spent = gained = 0
    for h in rows:
        by_kind[h["kind"]] = by_kind.get(h["kind"], 0) + 1
        spent += int(h.get("price", 0))
        gained += int(h.get("napas", 0))
    return {"count": len(rows), "by_kind": by_kind, "spent": spent, "rewards_napas": gained,
            "treasury_inflow": spent}
