"""Команда `.автоответчикг`: автоответчик для комментариев канала.

Как работает:
1. Игрок пишет `.автоответчикг` в комментариях под постом канала (это чат-обсуждение). Команда включает
   режим для этого поста; повторная команда выключает. В обычной группе режим включается на всю группу.
2. Пока режим включён, на новые комментарии аккаунт пишет в ЛС их авторам короткое приветствие
   («привет, как дела?» и т.п.). Получатели выбираются случайно: между рассылками держится пауза
   с разбросом, а всё, что пришло в паузу, пропускается.
3. Как только человек ответил, диалог с ним включается в обычный `.автоответчик` (kumar_autoresponder):
   дальше отвечает Кумар реплаем, с подписью «Кумар Бот».

Ограничения, без которых аккаунт быстро получит спам-блок Telegram:
- не больше DAILY_CAP первых сообщений в сутки и пауза MIN_GAP+ секунд между ними;
- каждому человеку пишем только один раз (список контактов хранится, не больше MAX_CONTACTS);
- не пишем ботам, своим контактам и тем, кто уже написал сам;
- «стоп», «отстань», «не пиши» и подобное сразу выключают автоответы этому человеку, больше ему не пишем;
- при PeerFlood (Telegram счёл рассылку спамом) или FloodWait режим ставится на паузу.
Приветствие подписано «Кумар Бот» со ссылкой: собеседник видит, что пишет автоматика.

Telethon здесь не импортируется: клиент и события приходят снаружи, поэтому логика проверяется тестами.
"""
from __future__ import annotations

import asyncio
import logging
import random
import re
import time

from kumar_autoresponder import _text_of, is_autoreply, signature_html

log = logging.getLogger("kumar.outreach")

DAILY_CAP = 20            # первых сообщений в сутки на аккаунт
MIN_GAP = 90.0            # минимальная пауза между первыми сообщениями, сек
GAP_JITTER = 60.0         # к паузе добавляется случайное 0..GAP_JITTER сек
MAX_CONTACTS = 2000       # сколько людей помним (старые забываются)
MAX_DIALOGS = 100         # сколько диалогов одновременно может перейти в автоответчик
MAX_THREADS = 10          # сколько постов/чатов с режимом одновременно
SPAM_PAUSE = 24 * 3600.0  # пауза после PeerFlood
SKIP_ERRORS = {"UserPrivacyRestrictedError", "UserIsBlockedError", "InputUserDeactivatedError",
               "UserDeactivatedError", "UserDeactivatedBanError", "UserIdInvalidError", "PeerIdInvalidError",
               "UserBannedInChannelError", "ChatWriteForbiddenError"}

GREETINGS = (
    "Привет! Как дела?",
    "Привет, как жизнь?",
    "Здарова! Как сам?",
    "Хай) Как настроение?",
    "Привет! Что нового?",
    "Здравствуй! Как твои дела?",
    "О, привет! Как ты?",
    "Привет-привет! Чем занят?",
)

STOP_RE = re.compile(
    r"(^|\W)(стоп|stop|отстань|отвали|отписка|отпишись|не\s+пиши|не\s+пишите|не\s+надо\s+писать|"
    r"хватит\s+писать|спам|заблокирую|заблочу|пошёл|пошел|иди\s+нах)(\W|$)", re.I)

USAGE = (
    "Автоответчик для комментариев:\n"
    "<code>.автоответчикг</code> — включить или выключить под этим постом\n"
    "<code>.автоответчикг вкл</code> / <code>.автоответчикг выкл</code>\n"
    "<code>.автоответчикг статус</code>\n"
    "Пиши команду в комментариях канала."
)


def wants_stop(text: str) -> bool:
    return bool(STOP_RE.search(text or ""))


def _thread_of(msg):
    """Номер ветки комментариев: пост в чате-обсуждении, под которым идёт переписка."""
    rt = getattr(msg, "reply_to", None)
    return getattr(rt, "reply_to_top_id", None) or getattr(rt, "reply_to_msg_id", None) or None


def _full_name(user) -> str:
    return " ".join(filter(None, [getattr(user, "first_name", None), getattr(user, "last_name", None)])) or "чат"


class Outreach:
    """Состояние в записи игрока: rec["outreach"][chat_id] — режимы, rec["outreach_log"] — суточный счётчик
    и пауза, rec["outreach_contacts"][user_id] — кому уже писали. Пауза между сообщениями и «занято»
    живут в памяти процесса."""

    def __init__(self, ar, rng=None, clock=time.monotonic, now=time.time):
        self._ar = ar               # Autoresponder: общее состояние и сохранение
        self._rng = rng or random.Random()
        self._clock = clock
        self._now = now
        self._next_at: dict[int, float] = {}
        self._busy: set[int] = set()

    # ---------- состояние ----------

    def _rec(self, own_id: int, create=False) -> dict:
        records = self._ar._records()
        if create:
            return records.setdefault(str(own_id), {})
        return records.get(str(own_id)) or {}

    def _modes(self, own_id: int) -> dict:
        modes = self._rec(own_id).get("outreach")
        return modes if isinstance(modes, dict) else {}

    def _contacts(self, own_id: int, create=False) -> dict:
        rec = self._rec(own_id, create)
        contacts = rec.get("outreach_contacts")
        if not isinstance(contacts, dict):
            if not create:
                return {}
            contacts = rec["outreach_contacts"] = {}
        return contacts

    def _day_log(self, own_id: int) -> dict:
        rec = self._rec(own_id, True)
        log_ = rec.get("outreach_log")
        if not isinstance(log_, dict):
            log_ = rec["outreach_log"] = {}
        today = time.strftime("%Y-%m-%d", time.gmtime(self._now()))
        if log_.get("day") != today:
            log_["day"] = today
            log_["sent"] = 0
        return log_

    def _remember(self, own_id: int, user_id: int, chat_id: int) -> dict:
        contacts = self._contacts(own_id, True)
        contacts[str(user_id)] = entry = {"ts": self._now(), "chat": str(chat_id), "replied": False, "stop": False}
        while len(contacts) > MAX_CONTACTS:
            contacts.pop(next(iter(contacts)))      # словарь хранит порядок вставки: уходят самые старые
        return entry

    # ---------- команда .автоответчикг ----------

    async def command(self, own_id: int, event, args: str) -> str:
        own_id, chat_id = int(own_id), int(event.chat_id)
        action = (args or "").strip().lower()
        if getattr(event, "is_private", False) or chat_id == own_id:
            return "⚠️ Эта команда пишется в комментариях под постом канала, а не в личных сообщениях."
        if bool(getattr(event, "is_channel", False)) and not getattr(event, "is_group", False):
            return "⚠️ Пиши команду в комментариях под постом, а не в самом канале."

        key = str(chat_id)
        current = self._modes(own_id).get(key)
        active = isinstance(current, dict) and bool(current.get("active"))

        if action in {"статус", "status"}:
            if not active:
                return "ℹ️ Автоответчик для комментариев здесь выключен. Включить: <code>.автоответчикг</code>"
            day = self._day_log(own_id)
            return ("📨 <b>Автоответчик для комментариев включён.</b>\n"
                    f"Написано людям: <b>{int(current.get('sent') or 0)}</b>, сегодня: "
                    f"<b>{int(day.get('sent') or 0)}/{DAILY_CAP}</b>. Ответили и перешли на автоответчик: "
                    f"<b>{int(current.get('replied') or 0)}</b>.\n"
                    "Выключить: <code>.автоответчикг</code>")
        if action in {"вкл", "on", "старт", "включить"}:
            want = True
        elif action in {"выкл", "off", "стоп", "stop", "выключить"}:
            want = False
        elif action == "":
            want = not active
        else:
            return USAGE

        if want == active:
            return ("ℹ️ Уже включён." if active else "ℹ️ Здесь автоответчик для комментариев и так выключен.")
        if not want:
            self._modes(own_id).pop(key, None)
            self._next_at.pop(chat_id, None)
            await self._ar._save("Автоответчик для комментариев выключен")
            return "⏹ Автоответчик для комментариев выключен."

        if sum(1 for a in self._modes(own_id).values() if isinstance(a, dict) and a.get("active")) >= MAX_THREADS:
            return (f"⚠️ Лимит — {MAX_THREADS} мест с этим режимом. "
                    "Выключи его в ненужном месте командой <code>.автоответчикг</code>.")
        rec = self._rec(own_id, True)
        modes = rec.get("outreach")
        if not isinstance(modes, dict):
            modes = rec["outreach"] = {}
        thread = _thread_of(getattr(event, "message", None))
        modes[key] = {"active": True, "title": await self._ar._chat_title(event), "thread": thread,
                      "since": self._now(), "sent": 0, "replied": 0}
        self._next_at[chat_id] = self._clock() + self._rng.uniform(0, GAP_JITTER)
        await self._ar._save("Автоответчик для комментариев включён")
        return ("📨 <b>Автоответчик для комментариев включён.</b>\n"
                f"Буду писать в ЛС случайным авторам новых комментариев (до {DAILY_CAP} в сутки, "
                "каждому один раз). Кто ответит, с тем дальше работает обычный автоответчик. "
                "Выключить: <code>.автоответчикг</code>")

    # ---------- входящие сообщения ----------

    async def on_incoming(self, own_id: int, client, event) -> bool:
        """True — сообщение обработано здесь и обычному автоответчику его отдавать не нужно."""
        own_id = int(own_id)
        if getattr(event, "out", False) or event.chat_id is None:
            return False
        if getattr(event, "is_private", False):
            return await self._on_private(own_id, event)
        if self._modes(own_id):
            await self._on_comment(own_id, client, event)
        return False

    async def _on_private(self, own_id: int, event) -> bool:
        user_id = int(event.chat_id)
        entry = self._contacts(own_id).get(str(user_id))
        if not isinstance(entry, dict):
            return False                              # человек не из рассылки: обычное поведение
        text = _text_of(event) or _text_of(getattr(event, "message", None))
        chats = self._ar._chats(own_id)
        if entry.get("stop"):
            return True                               # просил не писать: молчим навсегда
        if text and wants_stop(text):
            entry["stop"] = True
            entry["replied"] = True
            chats.pop(str(user_id), None)
            await self._ar._save("Собеседник попросил не писать")
            return True
        if entry.get("replied"):
            return False                              # дальше всё делает обычный автоответчик
        entry["replied"] = True
        if sum(1 for a in chats.values() if isinstance(a, dict) and a.get("outreach")) >= MAX_DIALOGS:
            await self._ar._save("Ответ на приветствие")
            return True
        sender = None
        try:
            sender = await event.get_sender()
        except Exception:
            pass
        rec = self._rec(own_id, True)
        if not isinstance(rec.get("autoresponder"), dict):
            rec["autoresponder"] = {}
        rec["autoresponder"][str(user_id)] = {"active": True, "title": _full_name(sender)[:60],
                                              "since": self._now(), "count": 0, "outreach": True}
        mode = self._modes(own_id).get(entry.get("chat"))
        if isinstance(mode, dict):
            mode["replied"] = int(mode.get("replied") or 0) + 1
        await self._ar._save("Диалог перешёл на автоответчик")
        return False                                  # это сообщение уже отвечает обычный автоответчик

    async def _on_comment(self, own_id: int, client, event) -> None:
        chat_id = int(event.chat_id)
        mode = self._modes(own_id).get(str(chat_id))
        if not (isinstance(mode, dict) and mode.get("active")):
            return
        msg = getattr(event, "message", None) or event
        if getattr(msg, "action", None) or getattr(msg, "via_bot_id", None) or is_autoreply(msg):
            return
        thread = mode.get("thread")
        if thread and thread not in {_thread_of(msg), getattr(msg, "id", None)}:
            return                                    # комментарий под другим постом
        if chat_id in self._busy or self._clock() < self._next_at.get(chat_id, float("-inf")):
            return
        day = self._day_log(own_id)
        if day.get("sent", 0) >= DAILY_CAP or self._now() < float(day.get("paused_until") or 0):
            return

        self._busy.add(chat_id)
        try:
            sender = await event.get_sender()
            user_id = getattr(sender, "id", None)
            if (sender is None or user_id is None or getattr(sender, "bot", False)
                    or getattr(sender, "is_self", False) or int(user_id) == own_id
                    or getattr(sender, "contact", False) or getattr(sender, "mutual_contact", False)
                    or getattr(sender, "deleted", False)):
                return
            if str(user_id) in self._contacts(own_id):
                return
            entry = self._remember(own_id, int(user_id), chat_id)   # помним до отправки: без повторных попыток
            text = self._rng.choice(GREETINGS) + "\n\n" + signature_html()
            try:
                await client.send_message(sender, text, parse_mode="html", link_preview=False)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                name = type(exc).__name__
                seconds = getattr(exc, "seconds", None)
                if name == "PeerFloodError":
                    day["paused_until"] = self._now() + SPAM_PAUSE
                    log.warning("outreach paused for 24h: PeerFlood own=%s", own_id)
                elif isinstance(seconds, (int, float)) and seconds > 0:
                    day["paused_until"] = self._now() + float(seconds)
                elif name not in SKIP_ERRORS:
                    log.warning("outreach send failed own=%s: %s", own_id, name)
                    self._next_at[chat_id] = self._clock() + MIN_GAP
                entry["failed"] = name
                return
            day["sent"] = int(day.get("sent") or 0) + 1
            mode["sent"] = int(mode.get("sent") or 0) + 1
            self._next_at[chat_id] = self._clock() + MIN_GAP + self._rng.uniform(0, GAP_JITTER)
            await self._ar._save("Приветствие комментатору")
        finally:
            self._busy.discard(chat_id)
