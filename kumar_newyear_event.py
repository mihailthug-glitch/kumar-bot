"""One-time New Year 2027 event, clocks in Europe/Warsaw.
Rewards and claim markers live together in the existing fenced economy snapshot.
The update notice has its own durable at-most-once ledger and stops at midnight.
"""
from __future__ import annotations

import asyncio
import copy
import secrets
import time
from html import escape
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import kumar_holiday_2027 as H
from kumar_tx import credit, credit_auth

WARSAW = ZoneInfo("Europe/Warsaw")
START = datetime(2026, 12, 31, 23, 58, tzinfo=WARSAW).timestamp()
MIDNIGHT = datetime(2027, 1, 1, 0, 0, tzinfo=WARSAW).timestamp()
NOTICE_END = MIDNIGHT - 5
END = datetime(2027, 1, 4, 0, 0, tzinfo=WARSAW).timestamp()
ULTRA_SECONDS = 30 * 86400
TITLE = "🎄Легенда 2026"
GIFT_NAPAS = 50000
GIFT_AUTH = 4999
SPOON_REWARD = 1000
SPOON_LIMIT = 10
SPOON_SECONDS = 10
PRESENTS = (("napas", 2500), ("napas", 5000), ("napas", 10000), ("authority", 250), ("authority", 500))
KEY = "newyear_2026"
PROMO = "newyear_2026_ultra"
NOTICE = (
    "🎄 KUMAR · NEW YEAR EDITION 2027\n\n"
    "Легенды, новогодняя обнова уже в мини-аппе!\n"
    "❄️ Праздничное оформление всего мини-аппа и новый Ultra Space с эксклюзивным стилем Aurora.\n"
    "⚡ Ultra Agent: цепочки действий в Telegram — сообщения, черновики, напоминания и управление чатами после подтверждения плана.\n"
    "🥗 Новая игра «Оливье» в разделе «Движ»: +1 000 напасов за ложку, 10 секунд на ложку, до 10 ложек в сутки.\n"
    "🎁 Каждому игроку: +50 000 напасов, +4 999 авторитета, титул «🎄Легенда 2026» и KUMAR ULTRA на 30 дней.\n"
    "🎁 Под ёлкой — ещё один бесплатный случайный подарок для каждого (один раз за ивент).\n"
    "Игра и подарки новым игрокам до 4 января, 00:00 по Польше.\n\n"
    "Залетай в Кумар, праздник начинается! 👑"
)
_dirty = 0


def _changed():
    global _dirty
    _dirty += 1


def active(now):
    return START <= now < END


def _state(econ):
    st = econ.get(KEY)
    if not isinstance(st, dict):
        st = {}
        econ[KEY] = st
    return st


def limited_title(econ):
    st = econ.get(KEY)
    return TITLE if isinstance(st, dict) and st.get("gift") is True else ""


def grant(econ, now=None, *, track_dirty=True):
    """Atomic synchronous mutation of one record; no privilege multiplier."""
    now = time.time() if now is None else float(now)
    if not active(now) or limited_title(econ):
        return False
    from kumar_os_core import get_plan, set_plan
    # Stage changes so an unexpected exception cannot leave a partial gift.
    draft = copy.deepcopy(econ)
    plan = get_plan(draft)
    if plan != "ultra":
        set_plan(draft, "ultra")
        draft[PROMO] = {"previous": plan, "expires": now + ULTRA_SECONDS,
                        "plan_ts": draft.get("os_plan_ts")}
    credit(draft, GIFT_NAPAS, reason="🎁 Новогодний подарок 2027", now=now)
    credit_auth(draft, GIFT_AUTH)
    st = _state(draft)
    st.update(gift=True, gift_at=now)
    econ.clear()
    econ.update(draft)
    if track_dirty:
        _changed()
    return True


def expire_ultra(econ, now=None):
    """Restore prior entitlement only if it is still our temporary grant."""
    now = time.time() if now is None else float(now)
    promo = econ.get(PROMO)
    if not isinstance(promo, dict):
        return False
    try:
        if now < float(promo["expires"]):
            return False
    except (ValueError, TypeError, KeyError):
        return False
    previous = promo.get("previous")
    econ.pop(PROMO, None)
    if (previous in ("free", "pro") and econ.get("os_plan") == "ultra"
            and econ.get("os_plan_ts") == promo.get("plan_ts")
            and econ.get("os_role") != "owner"):
        from kumar_os_core import set_plan
        set_plan(econ, previous)
    _changed()
    return True


def award_user(B, uid, name=None, now=None):
    now = time.time() if now is None else float(now)
    if not active(now) or H.positive_id(uid) is None:
        return False
    root = B.get_global_data().get("economy", {})
    existing = root.get(str(int(uid)), root.get(int(uid), {}))
    if isinstance(existing, dict) and limited_title(existing):
        return False
    return grant(B.get_user_economy(int(uid), name), now)


def sweep_existing(B, now):
    if not active(now):
        return 0
    root = B.get_global_data()
    if root.get("newyear_2026_initial_complete"):
        return 0
    count, failed = 0, False
    for raw, econ in list(root.get("economy", {}).items()):
        if H.positive_id(raw) is None or not isinstance(econ, dict):
            continue
        try:
            count += int(award_user(B, int(raw), now=now))
        except Exception as exc:
            failed = True
            print(f"[New Year event] gift error: {type(exc).__name__}", flush=True)
    if not failed:
        root["newyear_2026_initial_complete"] = True
        _changed()
    return count


def _day(now):
    return datetime.fromtimestamp(now, WARSAW).date().isoformat()


def view(econ, now=None):
    now = time.time() if now is None else float(now)
    st = econ.get(KEY) if isinstance(econ.get(KEY), dict) else {}
    same = st.get("day") == _day(now)
    promo = econ.get(PROMO) if isinstance(econ.get(PROMO), dict) else {}
    return {"start": START, "end": END, "active": active(now), "gift": bool(limited_title(econ)),
            "title": limited_title(econ), "ultra_until": promo.get("expires", 0),
            "spoons": int(st.get("spoons", 0)) if same else 0,
            "ready_at": float(st.get("ready_at", 0)) if same else 0,
            "spoon_limit": SPOON_LIMIT, "seconds": SPOON_SECONDS, "reward": SPOON_REWARD,
            "present": copy.deepcopy(st.get("present")) if isinstance(st.get("present"), dict) else None}


class EventError(ValueError):
    pass


def open_present(econ, now=None, *, track_dirty=True, choose=secrets.choice):
    now = time.time() if now is None else float(now)
    if not active(now):
        raise EventError("Новогодний ивент закрыт.")
    if not limited_title(econ):
        grant(econ, now, track_dirty=track_dirty)
    old = econ.get(KEY, {}).get("present")
    if isinstance(old, dict):
        return {"msg": "Подарок уже открыт.", "newyear": view(econ, now)}
    draft = copy.deepcopy(econ)
    kind, amount = choose(PRESENTS)
    if (kind, amount) not in PRESENTS:
        raise EventError("Не удалось выбрать подарок.")
    field = "balance" if kind=="napas" else "authority"
    before = int(draft.get(field, 0))
    if kind=="napas":
        credit(draft, amount, reason="🎁 Подарок под ёлкой",now=now)
    else:
        credit_auth(draft, amount)
    actual = int(draft.get(field, 0))-before
    label = "напасов" if kind=="napas" else "авторитета"
    reward = {"kind":kind,"amount":actual,"label":f"+{actual:,} {label}".replace(",", " "),"at":now}
    _state(draft)["present"] = reward
    econ.clear()
    econ.update(draft)
    if track_dirty:
        _changed()
    return {"msg": "🎁 Твой подарок: "+reward["label"], "kind":"win","newyear":view(econ,now)}


def play(econ, action, now=None, *, track_dirty=True):
    now = time.time() if now is None else float(now)
    if not active(now):
        raise EventError("Новогодний ивент закрыт.")
    if action == "present":
        return open_present(econ, now, track_dirty=track_dirty)
    if action not in ("start", "claim"):
        raise EventError("Неизвестное действие.")
    if not limited_title(econ):
        grant(econ, now, track_dirty=track_dirty)
    st = _state(econ)
    day = _day(now)
    if st.get("day") != day:
        st.update(day=day, spoons=0, ready_at=0)
    if int(st.get("spoons", 0)) >= SPOON_LIMIT:
        raise EventError("Сегодня уже съедено 10 ложек.")
    ready = float(st.get("ready_at", 0))
    if action == "start":
        if ready:
            return {"msg": "Ложка уже готовится.", "newyear": view(econ, now)}
        if now + SPOON_SECONDS >= END or _day(now + SPOON_SECONDS) != day:
            raise EventError("До окончания дня осталось меньше 10 секунд.")
        st["ready_at"] = now + SPOON_SECONDS
        if track_dirty:
            _changed()
        return {"msg": "🥄 Приятного аппетита!", "newyear": view(econ, now)}
    if not ready or now < ready:
        raise EventError("Ложка ещё не съедена.")
    credit(econ, SPOON_REWARD, reason="🥗 Новогоднее оливье", now=now)
    st.update(spoons=int(st.get("spoons", 0)) + 1, ready_at=0)
    if track_dirty:
        _changed()
    return {"msg": "🥗 +1 000 напасов!", "kind": "win", "newyear": view(econ, now)}


async def notice(B, *, clock=time.time, sleep=asyncio.sleep, can_send=lambda: True, path=None):
    if not START <= clock() < NOTICE_END:
        return
    ledger = H.Ledger(path or H.default_path().with_name("holiday-update-2027.sqlite3"))
    try:
        if ledger.get("done") or ledger.get("cancelled"):
            return
        ledger.recover()
        ledger.seed(H.recipient_ids(B.LONG_TERM_MEMORY))
        async def deliver(uid):
            if clock() >= NOTICE_END or not can_send():
                return False
            await asyncio.wait_for(B.bot.send_message(chat_id=uid, text=escape(NOTICE).replace("Легенды", H.mention(uid, "Легенда"), 1),
                                     parse_mode="HTML",
                                     disable_web_page_preview=True), timeout=min(6, max(.1, NOTICE_END-clock())))
            return True
        while clock() < NOTICE_END and can_send():
            uid = ledger.claim()
            if uid is None:
                break
            result = await H.send_one(B, ledger, uid, clock=clock, sleep=sleep, can_send=can_send,
                                      end=NOTICE_END, deliver=deliver)
            if result == "rate_limited":
                ledger.mark(uid, "failed")
                break
            ledger.mark(uid, result)
            await sleep(.08)
        if not can_send():
            return
        ledger.finish(expired=True)
        print("[New Year update] " + str(ledger.counts()), flush=True)
        # No additional mass message after midnight; report goes only to owner.
        if not ledger.get("reported"):
            with ledger.conn:
                ledger.put("reported", "1")
            counts = ledger.counts()
            try:
                await asyncio.wait_for(B.bot.send_message(chat_id=B.OWNER_TELEGRAM_ID,
                    text=f"🎄 Обнова: отправлено {counts.get('sent',0)}, недоступно {counts.get('blocked',0)}, "
                         f"ошибок/пропусков {sum(counts.get(k,0) for k in ('unknown','failed','expired','skipped','cancelled'))}.",
                    parse_mode=None), timeout=10)
            except Exception:
                pass
    finally:
        ledger.close()


async def watch(B, *, can_send=lambda: True, clock=time.time, sleep=asyncio.sleep):
    saved = -1
    while clock() < START and can_send():
        await sleep(min(60, START-clock()))
    while can_send() and clock() < END + ULTRA_SECONDS + 86400:
        now = clock()
        try:
            if active(now):
                sweep_existing(B, now)
            else:
                for econ in list(B.get_global_data().get("economy",{}).values()):
                    if isinstance(econ, dict) and PROMO in econ:
                        expire_ultra(econ, now)
            if saved != _dirty:
                generation = _dirty
                await B.save_memory_to_storage(reason="Новогодний ивент 2027")
                saved = generation
            if START <= clock() < NOTICE_END and B.get_global_data().get("newyear_2026_initial_complete"):
                await notice(B, clock=clock, sleep=sleep, can_send=can_send)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            print(f"[New Year event] {type(exc).__name__}", flush=True)
        await sleep(3 if clock() < MIDNIGHT else (15 if clock() < END else 300))
