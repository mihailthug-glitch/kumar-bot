"""One-time owner-authorized New Year greeting from the bot.

Only users with recorded private bot interaction are eligible. No group
messages, no contact scraping, no per-user LLM calls. A private SQLite ledger
is independent of game state, survives process restarts and prevents duplicate
attempts. A request with uncertain delivery is never resent.
"""
from __future__ import annotations

import asyncio
import os
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from html import escape

START = datetime(2026, 12, 31, 23, 5, tzinfo=timezone.utc).timestamp()
END = START + 30 * 60
PACE = 0.15  # 6–7 sends/s, leaving capacity for ordinary interactive traffic.
TEXT = (
    "С Новым 2027-м, легенда района! 🎄\n\n"
    "Желаю, чтобы в карманах не гулял ветер, здоровье не подводило, близкие были рядом, "
    "а удача заходила без стука. Пусть в новом году будет бабок как у Дона, нервов как у удава "
    "и побольше моментов, которые захочется вспомнить.\n\n"
    "2026-й закрыли. В 2027-м берём своё и не теряем себя. Спасибо, что ты в нашей движухе!\n\n"
    "Обнял. Твой Дон Кумар Напасович 👑"
)


def default_path():
    return Path.home() / ".kumar-private" / "holiday-2027.sqlite3"


def positive_id(raw):
    if isinstance(raw, bool) or not str(raw).isascii() or not str(raw).isdigit():
        return None
    uid = int(raw)
    return uid if 0 < uid < 2**63 else None


def mention(uid, label):
    """Telegram inline mention of the exact recipient, without another API request."""
    target = positive_id(uid)
    if target is None:
        raise ValueError("private recipient required")
    return f'<a href="tg://user?id={target}">{escape(label)}</a>'


def recipient_ids(memory):
    """Private chat metadata, or legacy private /start or activity markers.

    last_active_ts is populated by bot.update_chat_meta only in private chats.
    welcomed_v1 is set only by private /start. Respect OS announcement opt-outs.
    """
    if not isinstance(memory, dict):
        return []
    root = memory.get("_global")
    root = root if isinstance(root, dict) else {}
    economy = root.get("economy")
    economy = economy if isinstance(economy, dict) else {}
    ids = set()
    for raw, chat in memory.items():
        uid = positive_id(raw)
        if uid is None or not isinstance(chat, dict):
            continue
        meta = chat.get("chat_meta")
        if isinstance(meta, dict) and meta.get("type") == "private":
            ids.add(uid)
    for raw, econ in economy.items():
        uid = positive_id(raw)
        if uid is None or not isinstance(econ, dict):
            continue
        try:
            active = float(econ.get("last_active_ts") or 0) > 0
        except (ValueError, TypeError):
            active = False
        if active or econ.get("welcomed_v1") is True:
            ids.add(uid)
    return sorted(uid for uid in ids if opted_in(memory, uid))


def opted_in(memory, uid):
    root = memory.get("_global", {})
    economy = root.get("economy", {}) if isinstance(root, dict) else {}
    econ = (economy.get(str(uid), economy.get(uid, {})) if isinstance(economy, dict) else {})
    settings = econ.get("os_settings", {}) if isinstance(econ, dict) else {}
    if not isinstance(settings, dict):
        return True
    muted = settings.get("muted", [])
    return settings.get("notify_os", True) is not False and not (
        isinstance(muted, (list, tuple, set)) and "admin" in muted)


class Ledger:
    def __init__(self, path):
        path = Path(path)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if path.parent.stat().st_mode & 0o077:
            raise OSError("Holiday ledger directory must be private")
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
        if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:
            raise OSError("Holiday ledger must be a private regular file")
        self.conn = sqlite3.connect(path, timeout=5)
        self.conn.execute("PRAGMA synchronous=FULL")
        self.conn.executescript("""
        CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS recipients(
            uid INTEGER PRIMARY KEY,
            status TEXT NOT NULL DEFAULT 'pending'
        );
        """)

    def close(self):
        self.conn.close()

    def get(self, key, default=""):
        row = self.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def put(self, key, value):
        self.conn.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (key, value))

    def seed(self, ids):
        with self.conn:
            if self.get("seeded") or self.get("cancelled"):
                return
            self.conn.executemany("INSERT OR IGNORE INTO recipients(uid) VALUES(?)",
                                  [(uid,) for uid in ids])
            self.put("seeded", "1")

    def recover(self):
        with self.conn:
            self.conn.execute("UPDATE recipients SET status='unknown' WHERE status='sending'")

    def claim(self):
        # SQLite transaction serializes claims. Mark before the external send.
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            row = None if self.get("cancelled") else self.conn.execute(
                "SELECT uid FROM recipients WHERE status='pending' ORDER BY uid LIMIT 1"
            ).fetchone()
            if row:
                self.conn.execute("UPDATE recipients SET status='sending' WHERE uid=?", row)
            self.conn.commit()
            return row[0] if row else None
        except BaseException:
            self.conn.rollback()
            raise

    def mark(self, uid, status):
        with self.conn:
            self.conn.execute("UPDATE recipients SET status=? WHERE uid=? AND status='sending'", (status, uid))

    def cancel(self):
        with self.conn:
            self.put("cancelled", "1")
            self.conn.execute("UPDATE recipients SET status='cancelled' WHERE status='pending'")

    def finish(self, expired=False):
        with self.conn:
            if expired:
                self.conn.execute("UPDATE recipients SET status='expired' WHERE status='pending'")
            self.put("done", "1")

    def counts(self):
        return dict(self.conn.execute("SELECT status, count(*) FROM recipients GROUP BY status"))


def status_text(ledger, now):
    counts = ledger.counts()
    if ledger.get("cancelled"):
        phase = "Отменено"
    elif ledger.get("done"):
        phase = "Завершено"
    elif now < START:
        phase = "Запланировано на 01.01.2027, 00:05 (Польша)"
    elif now >= END:
        phase = "Время рассылки истекло"
    else:
        phase = "Отправляется"
    return (
        f"🎄 Новогодняя рассылка: {phase}\n"
        f"Отправлено: {counts.get('sent',0)}\n"
        f"Недоступно: {counts.get('blocked',0)}\n"
        f"Ошибка или не подтверждено: {counts.get('failed',0)+counts.get('unknown',0)+counts.get('sending',0)}\n"
        f"Пропущено/отменено: {counts.get('skipped',0)+counts.get('cancelled',0)+counts.get('expired',0)}\n"
        f"В очереди: {counts.get('pending',0)}"
    )


async def send_one(app, ledger, uid, *, clock, sleep, can_send, end=END, deliver=None, eligible=opted_in):
    """Retry explicit Telegram flood-wait only; do not retry an uncertain call."""
    for attempt in range(2):
        if ledger.get("cancelled") or clock() >= end or not can_send():
            return "cancelled" if ledger.get("cancelled") else "expired"
        if not eligible(app.LONG_TERM_MEMORY, uid):
            return "skipped"
        try:
            if deliver is None:
                await asyncio.wait_for(app.bot.send_message(
                    chat_id=uid, text=escape(TEXT).replace("легенда района", mention(uid, "легенда района"), 1),
                    parse_mode="HTML", disable_web_page_preview=True
                ), timeout=20)
            else:
                result = await asyncio.wait_for(deliver(uid), timeout=20)
                if result is False:
                    return "skipped"
            return "sent"
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            kind = type(exc).__name__
            if kind in ("TelegramForbiddenError", "TelegramBadRequest"):
                return "blocked"
            if kind == "TelegramRetryAfter":
                try:
                    wait = max(1.0, float(exc.retry_after)) + 0.5
                except (TypeError, ValueError, AttributeError):
                    return "failed"
                if attempt or clock() + wait >= end:
                    # Do not keep sending to other peers while rate-limited.
                    return "rate_limited"
                await sleep(wait)
                continue
            return "unknown"
    return "failed"


async def run(app, *, path=None, clock=time.time, sleep=asyncio.sleep, can_send=lambda: True):
    # No historical messages if this code remains installed after the event.
    if clock() >= END:
        return
    ledger = Ledger(path or default_path())
    try:
        if ledger.get("done") or ledger.get("cancelled"):
            return
        if clock() < START:
            print("[Holiday 2027] Waiting for 00:05 Europe/Warsaw", flush=True)
        while clock() < START:
            if ledger.get("cancelled") or not can_send():
                return
            await sleep(min(60, START-clock()))
        if clock() >= END or ledger.get("cancelled") or not can_send():
            return
        ledger.recover()
        ledger.seed(recipient_ids(app.LONG_TERM_MEMORY))
        while clock() < END and can_send():
            uid = ledger.claim()
            if uid is None:
                break
            result = await send_one(app, ledger, uid, clock=clock, sleep=sleep, can_send=can_send)
            if result == "rate_limited":
                ledger.mark(uid, "failed")
                # Stop the campaign rather than hammering Telegram.
                ledger.finish(expired=True)
                break
            ledger.mark(uid, result)
            await sleep(PACE)
        if not can_send():
            return  # Remaining pending rows resume after a healthy restart.
        ledger.finish(expired=clock() >= END)
        report = status_text(ledger, clock())
        print("[Holiday 2027] " + report.replace("\n", " | "), flush=True)
        # One owner-only result report. No additional recipient messages.
        if not ledger.get("reported"):
            with ledger.conn:
                ledger.put("reported", "1")
            try:
                await asyncio.wait_for(app.bot.send_message(
                    chat_id=app.OWNER_TELEGRAM_ID, text=report, parse_mode=None), 20)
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
        # Don't expose recipient identifiers or private data in logs.
        kind = type(exc).__name__
        print(f"[Holiday 2027] Error: {kind}", flush=True)
        if can_send():
            try:
                await asyncio.wait_for(app.bot.send_message(
                    chat_id=app.OWNER_TELEGRAM_ID,
                    text=f"⚠️ Новогодняя рассылка остановлена: {kind}. /newyear_status",
                    parse_mode=None), 20)
            except Exception:
                pass


async def owner_command(message, *, owner_id, cancel=False, path=None, clock=time.time, memory=None):
    if not message.from_user or message.from_user.id != owner_id or message.chat.type != "private":
        return
    ledger = Ledger(path or default_path())
    try:
        if cancel:
            ledger.cancel()
        report = status_text(ledger, clock())
        if clock() < START and not ledger.get("cancelled") and memory is not None:
            report += f"\nПолучателей по текущей базе: {len(recipient_ids(memory))}"
        await message.answer(report, parse_mode=None)
    finally:
        ledger.close()
