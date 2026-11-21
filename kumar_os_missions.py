"""Daily, server-validated KUMAR OS missions."""
from __future__ import annotations
from datetime import datetime, timezone
import time

MISSIONS = {
    "terminal_3": {"title": "Первый контакт", "description": "Выполни 3 команды в терминале", "event": "terminal_commands", "target": 3, "reward": 250},
    "scan_once": {"title": "Проверка периметра", "description": "Запусти одно сканирование scan", "event": "terminal_scan", "target": 1, "reward": 400},
    "decrypt_once": {"title": "Взлом сигнала", "description": "Успешно расшифруй сигнал через decrypt", "event": "terminal_decrypt", "target": 1, "reward": 750},
}

def _day(now: float) -> str:
    return datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d")

def snapshot(econ: dict, now: float | None = None) -> dict:
    now = time.time() if now is None else float(now)
    day = _day(now)
    state = econ.setdefault("os_missions", {"day": day, "claimed": []})
    if state.get("day") != day:
        state["day"] = day
        state["claimed"] = []
    events = (econ.get("os_v4_metrics") or {}).get("recent") or []
    since = now - (now % 86400)
    counts = {key: 0 for key in MISSIONS}
    counts["terminal_3"] = sum(1 for x in (econ.get("os_terminal") or {}).get("history", []) if float(x.get("ts", 0)) >= since)
    for event in events:
        if float(event.get("ts", 0)) < since:
            continue
        if event.get("event") == "terminal_scan": counts["scan_once"] += 1
        if event.get("event") == "terminal_decrypt": counts["decrypt_once"] += 1
    items = []
    for mid, meta in MISSIONS.items():
        progress = min(meta["target"], counts[mid])
        items.append({"id": mid, **meta, "progress": progress, "completed": progress >= meta["target"], "claimed": mid in state.get("claimed", [])})
    return {"day": day, "items": items, "completed": sum(x["completed"] for x in items), "total": len(items), "claimed": sum(x["claimed"] for x in items)}

def claim(econ: dict, mission_id: str, now: float | None = None) -> int:
    from kumar_tx import credit
    view = snapshot(econ, now)
    item = next((x for x in view["items"] if x["id"] == mission_id), None)
    if not item:
        raise ValueError("Задание не найдено.")
    if not item["completed"]:
        raise ValueError("Сначала выполни задание.")
    if item["claimed"]:
        raise ValueError("Награда за это задание уже получена.")
    econ["os_missions"]["claimed"].append(mission_id)
    credit(econ, int(item["reward"]), reason="KUMAR OS daily mission: " + mission_id)
    return int(item["reward"])
