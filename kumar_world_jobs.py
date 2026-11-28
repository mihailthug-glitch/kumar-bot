"""Kumar World: профессии. Задания создаёт только сервер, награда выдаётся после проверки.

Правила:
- задания выдаются сервером: клиент не может создать или выбрать задание;
- выполнение проверяется по собственным счётчикам визитов (kumar_world.visits);
- награда зависит от сложности (1–3), а не от желания клиента;
- защита от автоматизации: минимальное время выполнения задания, кулдаун между выплатами,
  срок жизни задания, однократная выплата по каждому заданию;
- суточный лимит профессий — 5 000 напасов на пользователя по UTC-суткам. Он независим
  от ежедневной награды (kumar_economy.daily_reward), поэтому у них разные счётчики;
- каждая выплата пишется в историю и в журнал движений баланса (reason у credit).

Казна при выплатах не меняется: это эмиссия в пределах суточного лимита, как и у заданий Kumar World.
"""
from __future__ import annotations

import hashlib

import kumar_world as KW
import kumar_world_economy as KWE
from kumar_tx import credit

PROFESSIONS = {
    "courier": {"title": "🚴 Курьер", "place": "post"},
    "builder": {"title": "🏗 Строитель", "place": "factory"},
    "taxi": {"title": "🚕 Таксист", "place": "station"},
    "mechanic": {"title": "🔧 Механик", "place": "parking"},
    "seller": {"title": "🛒 Продавец", "place": "supermarket"},
    "entrepreneur": {"title": "💼 Предприниматель", "place": "business_center"},
}
REWARD = {1: 200, 2: 500, 3: 1000}          # напасов за сложность 1, 2, 3
MIN_SECONDS = {1: 60, 2: 120, 3: 240}       # быстрее этого задание не выполнить (против автоматизации)
DAILY_CAP = 5000                            # максимум напасов от профессий за сутки на игрока
CLAIM_COOLDOWN = 60                         # секунд между двумя выплатами одного игрока
TASK_TTL = 6 * 3600                         # задание живёт 6 часов
ACTIVE_LIMIT = 3                            # открытых заданий одновременно
CLAIMED_KEEP = 500


class JobError(ValueError):
    pass


def _jobs(root: dict, uid) -> dict:
    w = KW._root(root)
    w.setdefault("jobs", {})
    return w["jobs"].setdefault(KW._key(uid), {"open": [], "claimed": [], "last_claim": 0.0,
                                               "day": -1, "paid": 0})


def _day(now: float) -> int:
    return int(now // 86400)


def _visits(root: dict, uid, place: str) -> int:
    return KW._root(root)["visits"].get(KW._key(uid), {}).get(place, {}).get("n", 0)


def _seed(uid, day: int, n: int) -> int:
    return int(hashlib.sha256(f"{KW._key(uid)}:{day}:{n}".encode()).hexdigest(), 16)


def issue_tasks(root: dict, uid, now: float) -> list[dict]:
    """Доводит число открытых заданий до ACTIVE_LIMIT. Вызывается сервером, не клиентом."""
    j = _jobs(root, uid)
    # истёкшие задания убираем
    j["open"] = [t for t in j["open"] if now - t["start_ts"] <= TASK_TTL]
    seq = 0
    names = sorted(PROFESSIONS)
    while len(j["open"]) < ACTIVE_LIMIT and seq < 50:
        h = _seed(uid, _day(now), seq)
        seq += 1
        prof = names[h % len(names)]
        diff = 1 + (h // len(names)) % 3
        task_id = f"{prof}-{diff}-{h % 10**6:06d}"
        if any(t["id"] == task_id for t in j["open"]) or task_id in j["claimed"]:
            continue
        place = PROFESSIONS[prof]["place"]
        j["open"].append({"id": task_id, "prof": prof, "diff": diff, "place": place,
                          "need": diff + 1, "start_visits": _visits(root, uid, place),
                          "start_ts": now, "reward": REWARD[diff]})
    return j["open"]


def progress(root: dict, uid, task: dict) -> int:
    return max(0, _visits(root, uid, task["place"]) - task["start_visits"])


def claim(root: dict, econ: dict, uid, task_id: str, tx_id: str, now: float) -> dict:
    tx_id = KWE._check_tx(root, tx_id)
    if KWE._seen(root, tx_id, uid, "job_pay"):
        return {"duplicate": True}
    j = _jobs(root, uid)
    task = next((t for t in j["open"] if t["id"] == task_id), None)
    if task is None:
        raise JobError("Такого задания нет или оно уже закрыто.")
    if now - task["start_ts"] > TASK_TTL:
        raise JobError("Задание истекло.")
    if progress(root, uid, task) < task["need"]:
        raise JobError(f"Задание не выполнено: {progress(root, uid, task)} из {task['need']}.")
    if now - task["start_ts"] < MIN_SECONDS[task["diff"]]:
        raise JobError("Слишком быстро для этого задания.")
    if now - j["last_claim"] < CLAIM_COOLDOWN:
        raise JobError("Подожди немного перед следующей выплатой.")
    day = _day(now)
    if j["day"] != day:
        j["day"], j["paid"] = day, 0
    room = DAILY_CAP - j["paid"]
    if room <= 0:
        raise JobError("Дневной лимит профессий исчерпан (5 000). Приходи завтра.")
    pay = min(task["reward"], room)
    credit(econ, pay, reason=f"Профессия: {PROFESSIONS[task['prof']]['title']}, сложность {task['diff']}",
           now=now)
    j["paid"] += pay
    j["last_claim"] = now
    j["open"] = [t for t in j["open"] if t["id"] != task_id]
    j["claimed"].append(task_id)
    del j["claimed"][:-CLAIMED_KEEP]
    KWE._record(root, tx_id, now, "job_pay", uid, reward=task_id, napas=pay, price=0)
    return {"task": task_id, "paid": pay, "capped": pay < task["reward"], "day_total": j["paid"]}


def view(root: dict, uid, now: float) -> dict:
    j = _jobs(root, uid)
    day = _day(now)
    paid = j["paid"] if j["day"] == day else 0
    return {
        "tasks": [{"id": t["id"], "prof": t["prof"], "title": PROFESSIONS[t["prof"]]["title"],
                   "diff": t["diff"], "reward": t["reward"], "progress": progress(root, uid, t),
                   "need": t["need"], "place": t["place"],
                   "ready": progress(root, uid, t) >= t["need"],
                   "expires_in": max(0, int(TASK_TTL - (now - t["start_ts"]))),
                   "wait_left": max(0, int(MIN_SECONDS[t["diff"]] - (now - t["start_ts"])))}
                  for t in j["open"]],
        "paid_today": paid,
        "daily_cap": DAILY_CAP,
    }
