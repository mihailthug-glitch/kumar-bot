"""Owner-authorized one-off Workspace 3.1 release announcement.
Uses the existing private, durable at-most-once campaign ledger. No game writes.
"""
from __future__ import annotations

import asyncio
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from kumar_holiday_2027 import Ledger, mention, opted_in, recipient_ids, send_one

END = datetime(2027, 1, 3, 0, 0, tzinfo=timezone.utc).timestamp()
PACE = 0.25  # <=4 releases notices/sec, share capacity with regular traffic.


def default_path():
    return Path.home() / ".kumar-private" / "workspace-31.sqlite3"


def economy(memory, uid):
    root = memory.get("_global", {})
    data = root.get("economy", {}) if isinstance(root, dict) else {}
    row = data.get(str(uid), data.get(uid)) if isinstance(data, dict) else None
    return row if isinstance(row, dict) else None


def eligible(memory, uid):
    econ = economy(memory, uid)
    if econ is None or not opted_in(memory, uid):
        return False
    prefs = econ.get("notify_prefs", {})
    return not isinstance(prefs, dict) or prefs.get("system", True) is not False


def players(memory):
    # The holiday helper establishes actual private bot contact; economy alone
    # (e.g. group-only players or simulated AI) is not grounds to DM.
    return [uid for uid in recipient_ids(memory) if eligible(memory, uid)]


def label(memory, uid):
    chat = memory.get(str(uid), memory.get(uid, {}))
    meta = chat.get("chat_meta", {}) if isinstance(chat, dict) else {}
    title = str(meta.get("title", "")) if isinstance(meta, dict) and meta.get("type") == "private" else ""
    username = re.search(r"\(@([A-Za-z0-9_]{3,32})\)$", title)
    if username:
        return "@" + username.group(1)
    econ = economy(memory, uid) or {}
    return str(econ.get("nickname") or econ.get("name") or "легенда района").strip()[:40] or "легенда района"


def message(memory, uid):
    return (
        f"👑 {mention(uid, label(memory, uid))}, район обновился!\n\n"
        "<b>КУМАР 3.1 — ТВОЙ ШТАБ ДНЯ</b>\n\n"
        "Теперь ты видишь подгон, квест, питомца и путь к следующему титулу за один заход. "
        "Поставь личную цель по напасам и следи, сколько осталось до неё. "
        "Бригады, битвы за город в LIVE и Кумреддит ждут тебя.\n\n"
        "Старый World закрыт; твои накопленные данные сохранены. "
        "Загляни в штаб: проверь, доступен ли сегодняшний подгон, и реши, за что возьмёшься первым.\n\n"
        "Кнопка ниже ведёт сразу в новый штаб. Увидимся на районе!\n"
        "— Кумар Напасович"
    )


def app_url(app):
    base = str(getattr(app, "WEBAPP_URL", "") or "").rstrip("/")
    try:
        split = urlsplit(base)
        if split.scheme == "https" and split.hostname and not split.username and not split.password and not split.query and not split.fragment:
            return base + "/app?workspace=31"
    except ValueError:
        pass
    return ""


def report(ledger):
    c = ledger.counts()
    return (
        "📢 Kumar Workspace 3.1 — рассылка\n"
        f"Статус: {'отменена' if ledger.get('cancelled') else 'завершена' if ledger.get('done') else 'в процессе'}\n"
        f"Telegram принял: {c.get('sent', 0)}\n"
        f"Недоступно: {c.get('blocked', 0)}\n"
        f"Не подтверждено/ошибка: {c.get('unknown', 0)+c.get('failed', 0)+c.get('sending', 0)}\n"
        f"Пропущено: {c.get('skipped', 0)+c.get('expired', 0)+c.get('cancelled', 0)}\n"
        f"В очереди: {c.get('pending', 0)}"
    )


async def run(app, *, path=None, clock=time.time, sleep=asyncio.sleep, can_send=lambda: True, deliver=None, report_owner=True, initial_delay=25):
    if clock() >= END or not can_send() or not app_url(app):
        return
    await sleep(initial_delay)
    if clock() >= END or not can_send():
        return
    ledger = Ledger(path or default_path())
    try:
        if ledger.get("done") or ledger.get("cancelled"):
            return
        ledger.recover()
        ledger.seed(players(app.LONG_TERM_MEMORY))

        async def send(uid):
            content = message(app.LONG_TERM_MEMORY, uid)
            if deliver is not None:
                return await deliver(uid, content, app_url(app))
            from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo
            return await app.bot.send_message(
                chat_id=uid, text=content, parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
                    text="🎯 Открыть штаб дня", web_app=WebAppInfo(url=app_url(app))
                )]]), disable_web_page_preview=True,
            )

        while clock() < END and can_send():
            uid = ledger.claim()
            if uid is None:
                break
            result = await send_one(app, ledger, uid, clock=clock, sleep=sleep,
                                    can_send=can_send, end=END, deliver=send, eligible=eligible)
            if result == "rate_limited":
                ledger.mark(uid, "failed")
                ledger.finish(expired=True)
                break
            ledger.mark(uid, result)
            await sleep(PACE)
        if not can_send():
            return
        ledger.finish(expired=clock() >= END)
        summary = report(ledger)
        print("[Workspace 3.1] " + summary.replace("\n", " | "), flush=True)
        if report_owner and not ledger.get("reported") and can_send():
            with ledger.conn:
                ledger.put("reported", "1")
            try:
                await asyncio.wait_for(app.bot.send_message(chat_id=app.OWNER_TELEGRAM_ID, text=summary, parse_mode=None), timeout=20)
            except Exception:
                pass
    finally:
        ledger.close()


async def watch(app, *, can_send=lambda: True):
    try:
        await run(app, can_send=can_send)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        print(f"[Workspace 3.1] Campaign stopped: {type(exc).__name__}", flush=True)


async def owner_command(msg, *, owner_id, cancel=False, path=None):
    if not msg.from_user or msg.from_user.id != owner_id or msg.chat.type != "private":
        return
    ledger = Ledger(path or default_path())
    try:
        if cancel:
            ledger.cancel()
        await msg.answer(report(ledger), parse_mode=None)
    finally:
        ledger.close()
