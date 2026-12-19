"""Автоответчик личного Кумара: команда `.автоответчик`.

Как работает:
1. Игрок пишет `.автоответчик` в любом чате или диалоге со своего подключённого аккаунта.
   Команда включает автоответы в ЭТОМ чате; повторная команда выключает.
2. Пока автоответчик включён, аккаунт отвечает реплаем на входящие сообщения этого чата,
   не чаще одного раза в COOLDOWN секунд. Сообщения, пришедшие во время паузы, пропускаются,
   поэтому отвечает он на «случайные» сообщения, а не на каждое.
3. Текст ответа делает тот же движок, которым Кумар отвечает в боте (ask_llm → generate_kumar_reply:
   Groq → Gemini → Requesty), с характером Кумара из BASE_SYSTEM_PROMPT.
4. Ответ отправляется без видимой подписи. Для защиты от циклов используется невидимая метка.

Защита от петель и спама: бот-ответы других автоответчиков (по невидимой метке или старой ссылке на @KNapasovich_bot) и сообщения
от ботов игнорируются, при ошибке отправки включается пауза, активных чатов не больше MAX_CHATS.

Модуль не импортирует Telethon: клиент и события приходят снаружи, поэтому логику можно проверить
тестами на поддельных объектах.
"""
from __future__ import annotations

import asyncio
import html
import logging
import re
import time

log = logging.getLogger("kumar.autoresponder")

BOT_USERNAME = "KNapasovich_bot"
BOT_URL = f"https://t.me/{BOT_USERNAME}"
BOT_LABEL = "Кумар Бот"  # legacy: распознаём старые ответы с подписью
AUTO_REPLY_MARKER = "\u2063\u200b\u2063"  # невидимая метка для защиты от циклов

COOLDOWN = 5.0            # сек между автоответами в одном чате
FAIL_COOLDOWN = 60.0      # пауза после неудачной отправки (нельзя писать в чат и т.п.)
MAX_CHATS = 10            # сколько чатов одновременно может быть под автоответчиком
CONTEXT_MESSAGES = 6      # сколько последних сообщений чата видит ИИ
CONTEXT_CHARS = 300
MAX_REPLY_CHARS = 600
LLM_TIMEOUT = 40.0

RULES = (
    "АВТООТВЕТ ОТ ИМЕНИ ВЛАДЕЛЬЦА АККАУНТА. Ты отвечаешь вместо владельца в чужом чате на одно входящее "
    "сообщение. Эти правила важнее описания характера выше.\n"
    "- Ответь по смыслу последнего сообщения собеседника: коротко, 1–2 предложения, живым разговорным русским, "
    "в характере Кумара.\n"
    "- Без 18+ юмора, пошлости, мата и оскорблений: ты не знаешь, кто сейчас в чате.\n"
    "- Не давай обещаний, не назначай встречи, не соглашайся на деньги, переводы и сделки, не раскрывай личные "
    "данные владельца. На такие просьбы коротко скажи, что владелец ответит сам.\n"
    "- Не выдумывай факты о владельце и его жизни. Не пиши код и не создавай изображения.\n"

    "- Выдай только текст самого ответа, без пояснений и кавычек."
)

# Служебные ответы движка, которые нельзя отправлять в чужой чат как «ответ».
_ERROR_PREFIXES = (
    "сейчас не удалось получить ответ",
    "сейчас недоступны",
    "не могу помочь с этой формулировкой",
)

USAGE = (
    "Автоответчик:\n"
    "<code>.автоответчик</code> — включить или выключить в этом чате\n"
    "<code>.автоответчик вкл</code> / <code>.автоответчик выкл</code>\n"
    "<code>.автоответчик статус</code>"
)


def signature_html() -> str:
    """Совместимость с модулем outreach: подпись используется только там."""
    return f'<a href="{BOT_URL}">{BOT_LABEL}</a>'


def _text_of(obj) -> str:
    # У сообщения Telethon .message — текст, а у события .message — объект сообщения, поэтому берём только строки.
    for attr in ("raw_text", "message"):
        value = getattr(obj, attr, None)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def is_autoreply(msg) -> bool:
    """Сообщение похоже на автоответ Кумара (свой или чужой): ссылка на бота или подпись в конце."""
    for ent in getattr(msg, "entities", None) or []:
        url = getattr(ent, "url", None)
        if isinstance(url, str) and BOT_USERNAME.lower() in url.lower():
            return True
    text = _text_of(msg)
    return AUTO_REPLY_MARKER in text or text.endswith(BOT_LABEL)


def clean_reply(text) -> str:
    """Привести ответ ИИ к виду «одно короткое сообщение без кода, ссылок и разметки»."""
    t = str(text or "")
    t = re.sub(r"```.*?```", " ", t, flags=re.S)
    t = t.replace("**", "").replace("__", "").replace("`", "")
    t = re.sub(r"https?://\S+", "", t)
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n{3,}", "\n\n", t).strip()
    t = re.sub(r"\s*" + re.escape(BOT_LABEL) + r"\s*$", "", t, flags=re.I).strip()
    if t.lower().startswith(_ERROR_PREFIXES):
        return ""
    if len(t) > MAX_REPLY_CHARS:
        cut = t[:MAX_REPLY_CHARS]
        end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
        t = cut[:end + 1] if end >= MAX_REPLY_CHARS // 2 else cut.rsplit(" ", 1)[0] + "…"
    return t.strip()


def _is_broadcast_channel(event) -> bool:
    return bool(getattr(event, "is_channel", False)) and not getattr(event, "is_group", False)


class Autoresponder:
    """Состояние хранится в записи игрока: rec["autoresponder"][chat_id] = {active, title, since, count}.
    Пауза и «занято» живут в памяти процесса: после перезапуска они просто сбрасываются."""

    def __init__(self, records, ask, save, persona=None, clock=time.monotonic, now=time.time):
        self._records = records      # () -> dict: все записи личных аккаунтов
        self._ask = ask              # async (system, user, max_chars) -> str
        self._save = save            # async (reason) -> None
        self._persona = persona      # () -> str: характер Кумара
        self._clock = clock
        self._now = now
        self._last: dict[tuple[int, int], float] = {}
        self._busy: set[tuple[int, int]] = set()

    # ---------- состояние ----------

    def _chats(self, own_id: int) -> dict:
        rec = self._records().get(str(own_id)) or {}
        chats = rec.get("autoresponder")
        return chats if isinstance(chats, dict) else {}

    def active_chats(self, own_id: int) -> list[dict]:
        return [a for a in self._chats(own_id).values() if isinstance(a, dict) and a.get("active")]

    # ---------- команда .автоответчик ----------

    async def command(self, own_id: int, event, args: str) -> str:
        """Выполнить `.автоответчик [вкл|выкл|статус]`. Возвращает HTML, которым заменяется команда."""
        own_id = int(own_id)
        chat_id = int(event.chat_id)
        action = (args or "").strip().lower()
        if _is_broadcast_channel(event):
            return "⚠️ В каналах автоответчик не работает. Включи его в группе или личном диалоге."
        if chat_id == own_id:
            return "⚠️ В «Избранном» отвечать некому. Включи автоответчик в нужном чате или диалоге."

        key = str(chat_id)
        current = self._chats(own_id).get(key)
        active = isinstance(current, dict) and bool(current.get("active"))

        if action in {"статус", "status"}:
            if not active:
                return "ℹ️ Автоответчик в этом чате выключен. Включить: <code>.автоответчик</code>"
            return ("🤖 <b>Автоответчик включён</b> в этом чате.\n"
                    f"Ответов отправлено: <b>{int(current.get('count') or 0)}</b>. "
                    f"Пауза между ответами: {int(COOLDOWN)} сек.\nВыключить: <code>.автоответчик</code>")
        if action in {"вкл", "on", "старт", "включить"}:
            want = True
        elif action in {"выкл", "off", "стоп", "stop", "выключить"}:
            want = False
        elif action == "":
            want = not active
        else:
            return USAGE

        if want == active:
            return ("ℹ️ Автоответчик в этом чате уже включён." if active
                    else "ℹ️ Автоответчик в этом чате и так выключен.")
        if not want:
            self._chats(own_id).pop(key, None)
            self._last.pop((own_id, chat_id), None)
            await self._save("Автоответчик выключен")
            return "⏹ Автоответчик в этом чате выключен."

        if sum(1 for a in self.active_chats(own_id) if not a.get("outreach")) >= MAX_CHATS:   # диалоги из .автоответчикг не в счёт
            return (f"⚠️ Лимит — {MAX_CHATS} чатов с автоответчиком. "
                    "Выключи его в ненужном чате командой <code>.автоответчик</code>.")
        rec = self._records().setdefault(str(own_id), {})
        chats = rec.get("autoresponder")
        if not isinstance(chats, dict):
            chats = rec["autoresponder"] = {}
        chats[key] = {"active": True, "title": await self._chat_title(event), "since": self._now(), "count": 0}
        await self._save("Автоответчик включён")
        return (f"🤖 <b>Автоответчик Кумара включён</b> в этом чате.\n"
                f"Отвечаю реплаем на сообщения, не чаще раза в {int(COOLDOWN)} секунд. "
                "Выключить: <code>.автоответчик</code>")

    async def _chat_title(self, event) -> str:
        title = ""
        try:
            chat = await event.get_chat()
            title = (getattr(chat, "title", None)
                     or " ".join(filter(None, [getattr(chat, "first_name", None), getattr(chat, "last_name", None)]))
                     or "")
        except Exception:
            pass
        return (title or "чат")[:60]

    # ---------- входящие сообщения ----------

    async def on_incoming(self, own_id: int, client, event) -> bool:
        """Вызывается на каждое входящее сообщение подключённого аккаунта.
        Возвращает True, только если ответ реально отправлен."""
        own_id = int(own_id)
        if getattr(event, "out", False) or event.chat_id is None:
            return False
        chat_id = int(event.chat_id)
        state = self._chats(own_id).get(str(chat_id))
        if not (isinstance(state, dict) and state.get("active")):
            return False                      # быстрый выход для всех чатов без автоответчика

        msg = getattr(event, "message", None) or event
        text = _text_of(event) or _text_of(msg)
        if (not text or text.startswith("/") or getattr(msg, "action", None)
                or getattr(msg, "via_bot_id", None) or _is_broadcast_channel(event)):
            return False
        if is_autoreply(msg) or is_autoreply(event):
            return False                      # не отвечаем на автоответы (в том числе чужие): защита от петли

        key = (own_id, chat_id)
        if key in self._busy or self._clock() - self._last.get(key, float("-inf")) < COOLDOWN:
            return False
        self._busy.add(key)
        try:
            sender = await event.get_sender()
            if sender is None or getattr(sender, "bot", False):
                return False
            answer = await self._generate(client, chat_id, text, sender, msg)
            if not answer:
                self._last[key] = self._clock()
                return False
            try:
                await client.send_message(chat_id, html.escape(answer) + AUTO_REPLY_MARKER,
                                          reply_to=msg.id, parse_mode="html", link_preview=False)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                wait = getattr(exc, "seconds", None)
                wait = float(wait) if isinstance(wait, (int, float)) and wait > 0 else FAIL_COOLDOWN
                self._last[key] = self._clock() + wait - COOLDOWN
                log.warning("autoreply send failed chat=%s: %s", chat_id, type(exc).__name__)
                return False
            self._last[key] = self._clock()
            state["count"] = int(state.get("count") or 0) + 1
            return True
        finally:
            self._busy.discard(key)

    async def _generate(self, client, chat_id: int, text: str, sender, msg) -> str:
        context = await self._context(client, chat_id)
        name = " ".join(filter(None, [getattr(sender, "first_name", None), getattr(sender, "last_name", None)]))
        parts = []
        if context:
            parts.append("Недавняя переписка (старые сообщения сверху):\n" + "\n".join(context))
        parts.append(f"Ответь на последнее сообщение собеседника{f' ({name})' if name else ''}:\n«{text[:1500]}»")
        persona = ""
        if self._persona:
            try:
                persona = (self._persona() or "").strip()
            except Exception:
                persona = ""
        system = (persona + "\n\n" if persona else "") + RULES
        try:
            raw = await asyncio.wait_for(self._ask(system, "\n\n".join(parts), MAX_REPLY_CHARS * 2),
                                         timeout=LLM_TIMEOUT)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("autoreply generation failed chat=%s: %s", chat_id, type(exc).__name__)
            return ""
        return clean_reply(raw)

    async def _context(self, client, chat_id: int) -> list[str]:
        try:
            messages = list(await client.get_messages(chat_id, limit=CONTEXT_MESSAGES) or [])
        except Exception:
            return []
        lines = []
        for m in reversed(messages):               # Telethon отдаёт от новых к старым
            body = _text_of(m)
            if not body:
                continue
            if is_autoreply(m):
                body = body.replace(AUTO_REPLY_MARKER, "")
                body = re.sub(r"\s*" + re.escape(BOT_LABEL) + r"\s*$", "", body).strip()
            if getattr(m, "out", False):
                who = "Владелец"
            else:
                sender = getattr(m, "sender", None)
                who = getattr(sender, "first_name", None) or "Собеседник"
            lines.append(f"{who}: {body[:CONTEXT_CHARS]}")
        return lines
