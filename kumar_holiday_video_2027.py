"""One-time owner-loaded New Year video. Independent from 00:05 text."""
from __future__ import annotations

import asyncio
import re
import time
from datetime import datetime, timezone

import kumar_holiday_2027 as H

START = datetime(2026, 12, 31, 23, 0, tzinfo=timezone.utc).timestamp()
END = START + 30 * 60
PACE = 0.35
GROUP_TYPES = ("group", "supergroup")


def default_path():
    return H.default_path().with_name("holiday-video-2027.sqlite3")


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


def status_text(ledger, now):
    if ledger.get("cancelled"):
        phase = "Отменено"
    elif ledger.get("done"):
        phase = "Завершено" if ledger.get("media_id") else "Не запущено: видео не загружено"
    elif now >= END:
        phase = "Время рассылки истекло"
    elif not ledger.get("media_id"):
        phase = "Ожидает видео от владельца"
    elif now < START:
        phase = "Запланировано на 01.01.2027, 00:00 (Польша)"
    else:
        phase = "Отправляется"
    counts = ledger.counts()
    return (
        f"🎆 Видеопоздравление: {phase}\n"
        f"Отправлено: {counts.get('sent', 0)}\n"
        f"Недоступно: {counts.get('blocked', 0)}\n"
        f"Ошибка/не подтверждено: {sum(counts.get(k, 0) for k in ('failed','unknown','sending'))}\n"
        f"Пропущено/отменено: {sum(counts.get(k, 0) for k in ('skipped','cancelled','expired'))}\n"
        f"В очереди: {counts.get('pending', 0)}"
    )


def is_owner(message, owner_id):
    return bool(message.from_user and message.from_user.id == owner_id and message.chat.type == "private")


async def owner_command(message, *, owner_id, action, path=None, clock=time.time):
    if not is_owner(message, owner_id):
        return
    ledger = H.Ledger(path or default_path())
    try:
        if action == "cancel":
            ledger.cancel()
        elif action == "upload":
            if clock() >= START or ledger.get("cancelled") or ledger.get("done"):
                await message.answer("Изменить видео уже нельзя.", parse_mode=None)
                return
            video = getattr(message, "video", None)
            document = getattr(message, "document", None)
            if video and video.file_id:
                media, kind = video, "video"
            elif document and document.file_id and getattr(document, "mime_type", "") == "video/mp4":
                media, kind = document, "document"
            else:
                await message.answer("Пришли видео в ЛС с подписью /newyear_video (или MP4-файл с этой подписью).", parse_mode=None)
                return
            with ledger.conn:
                ledger.put("media_id", media.file_id)
                ledger.put("media_kind", kind)
            await message.answer("✅ Видео принято. Отправка начнётся 1 января в 00:00 по Польше.", parse_mode=None)
        await message.answer(status_text(ledger, clock()), parse_mode=None)
    finally:
        ledger.close()


async def _deliver(app, ledger, uid, *, clock, can_send):
    """Check current identity/group authority; never mention a stale username."""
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
        target = "@" + username if re.fullmatch(r"[A-Za-z0-9_]{1,32}", username) else "легенда района"
        caption = f"С Новым 2027-м, {target}! 🎄👑"
    else:
        try:
            member = await asyncio.wait_for(app.bot.get_chat_member(uid, app.OWNER_TELEGRAM_ID), timeout=5)
            if member.user.id != app.OWNER_TELEGRAM_ID or member.status not in ("creator", "administrator"):
                return False
        except Exception as exc:
            if type(exc).__name__ == "TelegramRetryAfter":
                raise
            return False
        caption = "С Новым 2027-м, легенды района! 🎄👑"
    # Re-check after the awaited lookups: no send after cancellation, expiry or opt-out.
    if ledger.get("cancelled") or not can_send() or clock() >= END or not eligible(app.LONG_TERM_MEMORY, uid):
        return False
    options = dict(chat_id=uid, caption=caption, parse_mode=None, disable_notification=False)
    if ledger.get("media_kind") == "document":
        await app.bot.send_document(document=ledger.get("media_id"), **options)
    else:
        await app.bot.send_video(video=ledger.get("media_id"), **options)
    return True


async def run(app, *, path=None, clock=time.time, sleep=asyncio.sleep, can_send=lambda: True):
    if clock() >= END:
        return
    ledger = H.Ledger(path or default_path())
    try:
        if ledger.get("done") or ledger.get("cancelled"):
            return
        while clock() < START:
            if ledger.get("cancelled") or not can_send():
                return
            await sleep(min(60, START-clock()))
        if clock() >= END or ledger.get("cancelled") or not can_send():
            return
        if ledger.get("media_id"):
            ledger.recover()
            ledger.seed(sorted(set(H.recipient_ids(app.LONG_TERM_MEMORY)) | group_ids(app.LONG_TERM_MEMORY)))
            while clock() < END and can_send():
                uid = ledger.claim()
                if uid is None:
                    break
                result = await H.send_one(
                    app, ledger, uid, clock=clock, sleep=sleep, can_send=can_send,
                    end=END, eligible=eligible,
                    deliver=lambda uid: _deliver(app, ledger, uid, clock=clock, can_send=can_send),
                )
                if result == "rate_limited":
                    ledger.mark(uid, "failed")
                    ledger.finish(expired=True)
                    break
                ledger.mark(uid, result)
                await sleep(PACE)
        if not can_send():
            return
        ledger.finish(expired=clock() >= END)
        report = status_text(ledger, clock())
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


async def watch(app, *, can_send=lambda: True):
    try:
        await run(app, can_send=can_send)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        print(f"[Holiday Video 2027] Error: {type(exc).__name__}", flush=True)
        if can_send():
            try:
                await asyncio.wait_for(app.bot.send_message(chat_id=app.OWNER_TELEGRAM_ID,
                    text="⚠️ Видеопоздравление остановлено. /newyear_video_status", parse_mode=None), timeout=20)
            except Exception:
                pass
