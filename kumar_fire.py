"""Пожарная тревога Кумаргорода (этап 3).

Раз в сутки есть шанс пожара (детерминированно, sha256 от дня). Горит одно здание уровня 1+,
FIRE_HOURS часов. Спасение — обычный вклад в это здание через E.invest (списание делает
вызывающий код через kumar_tx.debit). Спасателей в каждый час ограничено RESCUERS_PER_HOUR
разными игроками. Погасили до конца срока — участникам значок «Спасатель».

Пожар сам по себе напасы не меняет и на здание эффекта не даёт: только порядок событий,
подсветка на карте и значки.
"""
from __future__ import annotations

import hashlib

import kumar_evolution as E


class FireError(ValueError):
    pass


DAY = 86400
HOUR = 3600
FIRE_HOURS = 6                 # сколько часов горит здание
FIRE_GOAL = 1500               # сколько нужно спасти вложениями, чтобы потушить
RESCUE_MIN = 100               # минимальный спасательный вклад
RESCUERS_PER_HOUR = 3          # сколько разных игроков в час могут спасать
FIRE_CHANCE_PERCENT = 25       # шанс пожара в сутки
KEEP_HISTORY = 5
KEEP_HOURS = 3                 # сколько часовых слотов спасателей хранить


def _h(text: str) -> int:
    return int(hashlib.sha256(text.encode("utf-8")).hexdigest(), 16)


def _fires(st: dict) -> dict:
    return st.setdefault("fires", {"active": None, "history": [], "badges": {},
                                   "day": -1, "rescuers": {}})


def _candidates(st: dict) -> list[str]:
    return sorted(bid for bid, b in st["buildings"].items()
                  if b["level"] >= 1 and not b.get("disabled"))


def tick(st: dict, now: float, notify) -> list[str]:
    """Раз в сутки может начаться пожар; по сроку пожар заканчивается. Возвращает новости.
    notify(uids, title, text, ref) — пуши участникам (вызывается из webapp через kumar_notify)."""
    f = _fires(st)
    news: list[str] = []
    cur = f.get("active")
    if cur and now >= cur["ends"]:
        f["active"] = None
        f["history"].append({"bid": cur["bid"], "result": "burned", "ts": int(now), "progress": cur["progress"]})
        news.append(f"🔥 {E.CATALOG[cur['bid']]['name']}: пожар догорел, спасти не успели.")
    day = int(now // DAY)
    if f["day"] != day:
        f["day"] = day
        cands = _candidates(st)
        if f["active"] is None and cands and _h(f"fire{day}") % 100 < FIRE_CHANCE_PERCENT:
            bid = cands[_h(f"fireb{day}") % len(cands)]
            f["active"] = {"bid": bid, "start": int(now), "ends": int(now) + FIRE_HOURS * HOUR,
                           "progress": 0, "contributors": {}}
            name = E.CATALOG[bid]["name"]
            news.append(f"🔥 Пожар: горит {name}! Спасайте вложениями.")
            notify(E.audience(st), "🔥 Пожар в городе",
                   f"Горит {name}. Спасайте вложениями, пока не догорело.", f"fire:{day}")
    _trim(f, now)
    return news


def _trim(f: dict, now: float) -> None:
    keep = int(now // HOUR) - KEEP_HOURS
    for k in list(f["rescuers"].keys()):
        if int(k) < keep:
            del f["rescuers"][k]
    if len(f["history"]) > KEEP_HISTORY:
        del f["history"][:len(f["history"]) - KEEP_HISTORY]


def rescue(st: dict, uid: int, amount, now: float, debit, req_id: str = "") -> dict:
    """Спасти горящее здание вложением. debit — тот же колбэк, что у E.invest (списание через kumar_tx)."""
    f = _fires(st)
    cur = f.get("active")
    if not cur or now >= cur["ends"]:
        raise FireError("Сейчас ничего не горит.")
    try:
        amt = int(amount)
    except (TypeError, ValueError):
        raise FireError("Некорректная сумма.")
    if amt < RESCUE_MIN:
        raise FireError(f"Спасательный вклад — от {RESCUE_MIN} напасов.")
    hour = str(int(now // HOUR))
    slot = f["rescuers"].setdefault(hour, [])
    if str(int(uid)) not in slot and len(slot) >= RESCUERS_PER_HOUR:
        raise FireError("В этот час спасателей уже достаточно. Приходи в следующий.")
    r = E.invest(st, uid, cur["bid"], amt, now, debit, req_id)
    if r.get("duplicate"):
        return {"ok": True, "duplicate": True}
    accepted = int(r["accepted"])
    if str(int(uid)) not in slot:
        slot.append(str(int(uid)))
    cur["progress"] += accepted
    cur["contributors"][str(int(uid))] = cur["contributors"].get(str(int(uid)), 0) + accepted
    out = cur["progress"] >= FIRE_GOAL
    if out:
        f["active"] = None
        f["history"].append({"bid": cur["bid"], "result": "out", "ts": int(now), "progress": cur["progress"]})
        for k in cur["contributors"]:
            f["badges"][k] = True
    _trim(f, now)
    return {"ok": True, "accepted": accepted, "out": out, "bid": cur["bid"]}


def view(st: dict, now: float, uid: int) -> dict:
    f = _fires(st)
    cur = f.get("active")
    hour = str(int(now // HOUR))
    slot = f["rescuers"].get(hour, [])
    me = str(int(uid))
    used = len(slot)
    active = None
    if cur and now < cur["ends"]:
        active = {
            "bid": cur["bid"], "name": E.CATALOG[cur["bid"]]["name"], "emoji": E.CATALOG[cur["bid"]]["emoji"],
            "progress": cur["progress"], "goal": FIRE_GOAL, "ends": cur["ends"],
            "my_rescued": cur["contributors"].get(me, 0),
        }
    return {
        "active": active,
        "can_rescue": active is not None and (me in slot or used < RESCUERS_PER_HOUR),
        "rescuers_left": max(0, RESCUERS_PER_HOUR - used),
        "rescue_min": RESCUE_MIN,
        "badge": bool(f["badges"].get(me)),
        "history": list(reversed(f["history"])),
    }
