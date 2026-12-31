"""Independent owner-loaded New Year videos, separate from 00:05 text."""
from __future__ import annotations

import asyncio
import re
import time
from datetime import datetime, timezone
from dataclasses import dataclass

import kumar_holiday_2027 as H

START = datetime(2026, 12, 31, 23, 0, tzinfo=timezone.utc).timestamp()
END = START + 30 * 60
PACE = 0.35
GROUP_TYPES = ("group", "supergroup")


@dataclass(frozen=True)
class Campaign:
    start: float
    local_time: str
    ledger_name: str
    upload_command: str
    title: str
    private_caption: str
    group_caption: str

    @property
    def end(self):
        return self.start + 30 * 60


MIDNIGHT = Campaign(START, "00:00", "holiday-video-2027.sqlite3",
    "/newyear_video", "Видеопоздравление",
    "С Новым 2027-м, {target}! 🎄👑",
    "С Новым 2027-м, легенды района! 🎄👑")
CLUB = Campaign(datetime(2027, 1, 1, 1, 0, tzinfo=timezone.utc).timestamp(),
    "02:00", "holiday-club-2027.sqlite3", "/newyear_club", "Видеопоздравление 02:00",
    "{target}, кто-то уже лёг спать, а у нас всё только начинается! 🔥",
    "Кто-то уже лёг спать, а у нас всё только начинается! 🔥")


def default_path(campaign=MIDNIGHT):
    return H.default_path().with_name(campaign.ledger_name)


def group_ids(memory):
    result = set()
    for raw, chat in memory.items():
        if not isinstance(chat, dict) or not re.fullmatch(r"-[0-9]+", str(raw)):
            continue
        meta = chat.get("chat_meta")
        uid = int(raw)
        if -(2**63) < uid < 0 and isinstance(meta, dict) and meta.get("type") in GROUP_TYPES:
            result.add(uid)
    return result


def eligible(memory, uid):
    return H.opted_in(memory, uid) if uid > 0 else uid in group_ids(memory)


def status_text(ledger, now, campaign=MIDNIGHT):
    if ledger.get("cancelled"):
        phase = "Отменено"
    elif ledger.get("done"):
        phase = "Завершено" if ledger.get("media_id") else "Не запущено: видео не загружено"
    elif now >= campaign.end:
        phase = "Время рассылки истекло"
    elif not ledger.get("media_id"):
        phase = "Ожидает видео от владельца"
    elif now < campaign.start:
        phase = f"Запланировано на 01.01.2027, {campaign.local_time} (Польша)"
    else:
        phase = "Отправляется"
    counts = ledger.counts()
    return (
        f"🎆 {campaign.title}: {phase}\n"
        f"Отправлено: {counts.get('sent', 0)}\n"
        f"Недоступно: {counts.get('blocked', 0)}\n"
        f"Ошибка/не подтверждено: {sum(counts.get(k, 0) for k in ('failed','unknown','sending'))}\n"
        f"Пропущено/отменено: {sum(counts.get(k, 0) for k in ('skipped','cancelled','expired'))}\n"
        f"В очереди: {counts.get('pending', 0)}"
    )


def is_owner(message, owner_id):
    return bool(message.from_user and message.from_user.id == owner_id and message.chat.type == "private")


async def owner_command(message, *, owner_id, action, path=None, clock=time.time, campaign=MIDNIGHT):
    if not is_owner(message, owner_id):
        return
    ledger = H.Ledger(path or default_path(campaign))
    try:
        if action == "cancel":
            ledger.cancel()
        elif action == "upload":
            if clock() >= campaign.start or ledger.get("cancelled") or ledger.get("done"):
                await message.answer("Изменить видео уже нельзя.", parse_mode=None)
                return
            video = getattr(message, "video", None)
            document = getattr(message, "document", None)
            if video and video.file_id:
                media, kind = video, "video"
            elif document and document.file_id and getattr(document, "mime_type", "") == "video/mp4":
                media, kind = document, "document"
            else:
                await message.answer(f"Пришли видео в ЛС с подписью {campaign.upload_command} (или MP4-файл с этой подписью).", parse_mode=None)
                return
            with ledger.conn:
                ledger.put("media_id", media.file_id)
                ledger.put("media_kind", kind)
            await message.answer(f"✅ Видео принято. Отправка начнётся 1 января в {campaign.local_time} по Польше.", parse_mode=None)
        await message.answer(status_text(ledger, clock(), campaign), parse_mode=None)
    finally:
        ledger.close()


async def _deliver(app, ledger, uid, *, clock, can_send, campaign=MIDNIGHT):
    """Check current identity/group authority; never mention a stale username."""
    parse_mode = None
    if uid > 0:
        username = ""
        try:
            chat = await asyncio.wait_for(app.bot.get_chat(uid), timeout=5)
            if chat.id != uid or chat.type != "private":
                return False
            username = getattr(chat, "username", None) or ""
        except Exception as exc:
            if type(exc).__name__ in ("TelegramRetryAfter", "TelegramForbiddenError", "TelegramBadRequest"):
                raise
            # A temporary lookup failure doesn't require a guessed mention.
        if re.fullmatch(r"[A-Za-z0-9_]{1,32}", username):
            caption = campaign.private_caption.format(target="@"+username)
        else:
            caption = campaign.private_caption.format(target=H.mention(uid, "легенда района"))
            parse_mode = "HTML"
    else:
        try:
            member = await asyncio.wait_for(app.bot.get_chat_member(uid, app.OWNER_TELEGRAM_ID), timeout=5)
            if member.user.id != app.OWNER_TELEGRAM_ID or member.status not in ("creator", "administrator"):
                return False
        except Exception as exc:
            if type(exc).__name__ == "TelegramRetryAfter":
                raise
            return False
        caption = campaign.group_caption
    # Re-check after the awaited lookups: no send after cancellation, expiry or opt-out.
    if ledger.get("cancelled") or not can_send() or clock() >= campaign.end or not eligible(app.LONG_TERM_MEMORY, uid):
        return False
    options = dict(chat_id=uid, caption=caption, parse_mode=parse_mode, disable_notification=False)
    if ledger.get("media_kind") == "document":
        await app.bot.send_document(document=ledger.get("media_id"), **options)
    else:
        await app.bot.send_video(video=ledger.get("media_id"), **options)
    return True


async def run(app, *, path=None, clock=time.time, sleep=asyncio.sleep, can_send=lambda: True, campaign=MIDNIGHT):
    if clock() >= campaign.end:
        return
    ledger = H.Ledger(path or default_path(campaign))
    try:
        if ledger.get("done") or ledger.get("cancelled"):
            return
        while clock() < campaign.start:
            if ledger.get("cancelled") or not can_send():
                return
            await sleep(min(60, campaign.start-clock()))
        if clock() >= campaign.end or ledger.get("cancelled") or not can_send():
            return
        if ledger.get("media_id"):
            ledger.recover()
            ledger.seed(sorted(set(H.recipient_ids(app.LONG_TERM_MEMORY)) | group_ids(app.LONG_TERM_MEMORY)))
            while clock() < campaign.end and can_send():
                uid = ledger.claim()
                if uid is None:
                    break
                result = await H.send_one(
                    app, ledger, uid, clock=clock, sleep=sleep, can_send=can_send,
                    end=campaign.end, eligible=eligible,
                    deliver=lambda uid: _deliver(app, ledger, uid, clock=clock, can_send=can_send, campaign=campaign),
                )
                if result == "rate_limited":
                    ledger.mark(uid, "failed")
                    ledger.finish(expired=True)
                    break
                ledger.mark(uid, result)
                await sleep(PACE)
        if not can_send():
            return
        ledger.finish(expired=clock() >= campaign.end)
        report = status_text(ledger, clock(), campaign)
        print("[Holiday Video 2027] " + report.replace("\n", " | "), flush=True)
        if not ledger.get("reported"):
            with ledger.conn:
                ledger.put("reported", "1")
            try:
                await asyncio.wait_for(app.bot.send_message(chat_id=app.OWNER_TELEGRAM_ID, text=report, parse_mode=None), timeout=20)
            except Exception:
                pass
    finally:
        ledger.close()


async def watch(app, *, can_send=lambda: True, campaign=MIDNIGHT):
    try:
        await run(app, can_send=can_send, campaign=campaign)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        print(f"[Holiday Video 2027] Error: {type(exc).__name__}", flush=True)
        if can_send():
            try:
                await asyncio.wait_for(app.bot.send_message(chat_id=app.OWNER_TELEGRAM_ID,
                    text=f"⚠️ {campaign.title} остановлено. {campaign.upload_command}_status", parse_mode=None), timeout=20)
            except Exception:
                pass
