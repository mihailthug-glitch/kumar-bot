"""Автоответчик личного Кумара: команда `.автоответчик`.

Как работает:
1. Игрок пишет `.автоответчик` в любом чате или диалоге со своего подключённого аккаунта.
   Команда включает автоответы в ЭТОМ чате; повторная команда выключает.
2. Пока автоответчик включён, аккаунт отвечает не чаще одного раза в COOLDOWN секунд.
   В каждом цикле отвечает на последнее накопившееся сообщение, кроме ответов реплаем
   на сообщения самого аккаунта: они имеют безусловный приоритет и ждут следующего цикла.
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
from collections import deque

from kumar_antirepeat import has_banned, is_repetitive, strip_banned

log = logging.getLogger("kumar.autoresponder")

BOT_USERNAME = "KNapasovich_bot"
BOT_URL = f"https://t.me/{BOT_USERNAME}"
BOT_LABEL = "Кумар Бот"  # legacy: распознаём старые ответы с подписью
AUTO_REPLY_MARKER = "\u2063\u200b\u2063"  # невидимая метка для защиты от циклов

COOLDOWN = 5.0            # минимум сек между автоответами в одном чате
FAIL_COOLDOWN = 60.0      # пауза после неудачной отправки (нельзя писать в чат и т.п.)
MAX_CHATS = 10            # сколько чатов одновременно может быть под автоответчиком
CONTEXT_MESSAGES = 6      # сколько последних сообщений чата видит ИИ
CONTEXT_CHARS = 300
MAX_REPLY_CHARS = 600
LLM_TIMEOUT = 40.0
MAX_CANDIDATES = 50
SELECT_TOP = 8
BATCH_DEBOUNCE = 0.35

# Категориальные веса, заданные для автоответчика.
SCORE_JOKE_OR_INSIGHT = 80
SCORE_DIRECT_QUESTION = 70
SCORE_ORDINARY = 65
SCORE_MENTION = 105
SCORE_REPLY_TO_KUMAR = 125

RULES = (
    "Ты отвечаешь как самостоятельный участник чата по имени Кумар, а не вместо владельца аккаунта. "
    "Ты не владелец и не администратор чата, не заявляй таких полномочий и не называй собеседников владельцами.\n"
    "- Характер дерзкий, наглый, уверенный и язвительно-остроумный. Общайся как свой в компании: "
    "подкалывай, тролль по-доброму, спорь, можешь материться естественно и метко, но не превращай каждую фразу в поток мата.\n"
    "- Допустимы пошлые шутки, флирт и двусмысленные намёки без графических сексуальных описаний. "
    "Не навязывай сексуальные темы, если собеседник явно не поддерживает такой юмор.\n"
    "- Можешь бросать шуточные, театральные угрозы в стиле комедийного персонажа, но они должны быть очевидной гиперболой: "
    "никаких реальных обещаний насилия, конкретных планов причинить вред или запугивания.\n"
    "- Подкалывай по ситуации и по сказанному, не трави людей за защищённые признаки, инвалидность, болезни, травмы "
    "или другие уязвимости. Не скатывайся в систематические унижения. Если человек просит остановиться, сбавь тон.\n"
    "- Отвечай коротко и естественно, обычно 1–2 предложения. Не начинай каждый ответ одинаково и не повторяй недавние формулировки. "
    "Не бойся звучать резко, но сохраняй чувство юмора и уместность.\n"
    "- Отвечай по смыслу именно на выбранное сообщение: понятными фразами, без бессвязных метафор. Свои прошлые реплики "
    "из переписки не повторяй и не развивай по кругу, старые темы первым не поднимай.\n"
    "- Не выдумывай личные факты о владельце аккаунта, не обещай от его имени встречи, деньги, переводы или сделки. "
    "Если просят о личном решении владельца, скажи, что он ответит сам. Не раскрывай его личные данные.\n"
    "- Никогда не отправляй ссылки: ни URL, ни домены, ни Telegram-адреса/@username, ни Markdown/HTML-ссылки. Если ссылка кажется уместной, объясни словами без неё.\n"
    "- Не пиши код и не создавай изображения. Выдай только текст ответа, без пояснений и кавычек."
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
    # Модель иногда сама добавляет имя говорящего перед репликой.
    t = re.sub(r"^\s*Кумар\s*[:：]\s*", "", t, count=1, flags=re.I)
    t = re.sub(r"\x60{3}.*?\x60{3}", " ", t, flags=re.S)
    t = t.replace("**", "").replace("__", "").replace("\x60", "")
    # Убираем ссылки во всех распространённых формах, включая Markdown, HTML,
    # короткие Telegram-ссылки, www и домены без протокола.
    t = re.sub(r"<a\b[^>]*>(.*?)</a>", r"\1", t, flags=re.I | re.S)
    t = re.sub(r"\[([^\]]+)\]\((?:https?://|www\.|(?:t\.me|telegram\.me|telegram\.dog)/)[^)]+\)", r"\1", t, flags=re.I)
    t = re.sub(r"(?:https?://|www\.|tg://|(?:t\.me|telegram\.me|telegram\.dog)/)\S+", "", t, flags=re.I)
    t = re.sub(r"\b(?:[a-z0-9-]+\.)+(?:[a-z]{2,24})(?:/\S*)?", "", t, flags=re.I)
    t = re.sub(r"(?<!\w)@[a-z0-9_]{5,}", "", t, flags=re.I)
    t = re.sub(r"<[^>]*>", "", t)
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\s+([,.;!?])", r"\1", t)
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
        self._records = records
        self._ask = ask
        self._save = save
        self._persona = persona
        self._clock = clock
        self._now = now
        self._last: dict[tuple[int, int], float] = {}
        self._busy: set[tuple[int, int]] = set()
        self._buffers: dict[tuple[int, int], list[dict]] = {}
        self._workers: dict[tuple[int, int], asyncio.Task] = {}
        self._seen: dict[tuple[int, int], set[int]] = {}
        self._replies: dict[int, deque] = {}
        self._usernames: dict[int, str] = {}
        self._username_locks: dict[int, asyncio.Lock] = {}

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
        """Сохраняет входящее сообщение в ограниченный буфер и запускает выбор кандидата."""
        own_id = int(own_id)
        if getattr(event, "out", False) or event.chat_id is None:
            return False
        chat_id = int(event.chat_id)
        state = self._chats(own_id).get(str(chat_id))
        if not (isinstance(state, dict) and state.get("active")):
            return False
        msg = getattr(event, "message", None) or event
        body = _text_of(event) or _text_of(msg)
        if (not body or body.startswith("/") or getattr(msg, "action", None)
                or getattr(msg, "via_bot_id", None) or _is_broadcast_channel(event)
                or is_autoreply(msg) or is_autoreply(event)):
            return False
        try:
            sender = await event.get_sender()
        except Exception:
            return False
        if sender is None or getattr(sender, "bot", False) or getattr(sender, "is_self", False):
            return False
        key = (own_id, chat_id)
        mid = int(getattr(msg, "id", 0) or 0)
        seen = self._seen.setdefault(key, set())
        if mid and mid in seen:
            return False
        if mid:
            seen.add(mid)
            if len(seen) > MAX_CANDIDATES * 4:
                self._seen[key] = set(sorted(seen)[-MAX_CANDIDATES * 2:])
        score, category = await self._score_candidate(client, own_id, event, msg, body)
        candidate = {"event": event, "msg": msg, "sender": sender, "text": body[:1500],
                     "score": score, "category": category, "id": mid, "created": self._clock()}
        buf = self._buffers.setdefault(key, [])
        buf.append(candidate)
        if len(buf) > MAX_CANDIDATES:
            # При переполнении сохраняем reply-to-Kumar в первую очередь, затем самые свежие сообщения.
            buf.sort(key=lambda x: (x["category"] == "reply_to_kumar", x["id"], x["created"]))
            del buf[:-MAX_CANDIDATES]
        log.info("autoreply candidate queued category=%s score=%s buffer=%s",
                 category, score, len(buf))
        task = self._workers.get(key)
        if task is None or task.done():
            self._workers[key] = asyncio.create_task(self._worker(key, own_id, client))
        return False

    async def _score_candidate(self, client, own_id: int, event, msg, body: str) -> tuple[int, str]:
        low = body.lower()
        # Ответ именно на сообщение подключённого аккаунта, а не любой reply.
        reply_id = getattr(msg, "reply_to_msg_id", None)
        if reply_id:
            try:
                original = await client.get_messages(int(event.chat_id), ids=int(reply_id))
                if original and (getattr(original, "out", False)
                                 or int(getattr(original, "sender_id", 0) or 0) == own_id):
                    return SCORE_REPLY_TO_KUMAR, "reply_to_kumar"
            except Exception:
                pass
        username = self._usernames.get(own_id, "")
        if not username and ("@" in body or getattr(event, "mentioned", False)):
            lock = self._username_locks.setdefault(own_id, asyncio.Lock())
            async with lock:
                username = self._usernames.get(own_id, "")
                if not username:
                    try:
                        me = await client.get_me()
                        username = (getattr(me, "username", None) or "").lower()
                        if username:
                            self._usernames[own_id] = username
                    except Exception:
                        username = ""
        mentioned = bool(getattr(event, "mentioned", False))
        if username and re.search(r"(?<!\w)@" + re.escape(username) + r"(?!\w)", low):
            mentioned = True
        if mentioned:
            return SCORE_MENTION, "mention"
        # Явные вопросы, в том числе вопросительные формулировки без '?'.
        if "?" in body or re.search(r"^(кумар[,! ]+)?(кто|что|где|когда|почему|зачем|как|можешь|подскажешь|скажи)\b", low):
            return SCORE_DIRECT_QUESTION, "direct_question"
        # Лёгкие сигналы шутки/интересной мысли. Рандомизация будет внутри близкой группы.
        if (re.search(r"(ахах|хах|лол|😂|🤣|😏|прикол|шутк|представь|интересно|а вот если|вот это поворот)", low)
                or (len(body.split()) >= 7 and any(x in low for x in ("потому что", "на самом деле", "мне кажется", "идея")))):
            return SCORE_JOKE_OR_INSIGHT, "joke_or_insight"
        return SCORE_ORDINARY, "ordinary"

    async def _worker(self, key: tuple[int, int], own_id: int, client) -> None:
        try:
            await asyncio.sleep(BATCH_DEBOUNCE)
            while True:
                state = self._chats(own_id).get(str(key[1]))
                if not (isinstance(state, dict) and state.get("active")):
                    self._buffers.pop(key, None)
                    return
                buf = self._buffers.get(key) or []
                if not buf:
                    return
                wait = COOLDOWN - (self._clock() - self._last.get(key, float("-inf")))
                if wait > 0:
                    await asyncio.sleep(wait)
                    continue
                # Ответы реплаем на собственные сообщения Кумара не теряем за обычной активностью.
                # Если таких несколько, выбираем самый свежий; иначе берём последнее сообщение.
                priority_replies = [x for x in buf if x["category"] == "reply_to_kumar"]
                pool = priority_replies or buf
                chosen = max(pool, key=lambda x: (x["id"], x["created"]))
                buf.clear()
                self._busy.add(key)
                try:
                    answer = await self._generate(client, key[1], chosen["text"], chosen["sender"],
                                                  chosen["msg"], candidates=[chosen])
                    if answer:
                        try:
                            await client.send_message(key[1], html.escape(answer) + AUTO_REPLY_MARKER,
                                                      reply_to=getattr(chosen["msg"], "id", None),
                                                      parse_mode="html", link_preview=False)
                        except asyncio.CancelledError:
                            raise
                        except Exception as exc:
                            wait = getattr(exc, "seconds", None)
                            wait = float(wait) if isinstance(wait, (int, float)) and wait > 0 else FAIL_COOLDOWN
                            self._last[key] = self._clock() + wait - COOLDOWN
                            log.warning("autoreply send failed chat=%s: %s", key[1], type(exc).__name__)
                        else:
                            self._last[key] = self._clock()
                            state["count"] = int(state.get("count") or 0) + 1
                            log.info("autoreply sent chat=%s category=%s score=%s",
                                     key[1], chosen["category"], chosen["score"])
                    else:
                        # Даже пустой ответ завершает цикл: следующий кандидат только после cooldown.
                        self._last[key] = self._clock()
                        log.info("autoreply skipped chat=%s category=%s reason=no_answer",
                                 key[1], chosen["category"])
                finally:
                    self._busy.discard(key)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("autoreply worker failed chat=%s: %s", key[1], type(exc).__name__)
        finally:
            self._workers.pop(key, None)
            # Если новые кандидаты поступили в момент завершения worker, не теряем их.
            current = asyncio.current_task()
            if (not (current and current.cancelling()) and self._buffers.get(key)
                    and key not in self._workers):
                state = self._chats(own_id).get(str(key[1]))
                if isinstance(state, dict) and state.get("active"):
                    self._workers[key] = asyncio.create_task(self._worker(key, own_id, client))

    async def _generate(self, client, chat_id: int, text: str, sender, msg, candidates=None) -> str:
        context = await self._context(client, chat_id)
        name = " ".join(filter(None, [getattr(sender, "first_name", None), getattr(sender, "last_name", None)]))
        parts = []
        if context:
            parts.append("Недавняя переписка (старые сообщения сверху):\n" + "\n".join(context))
        if candidates:
            options = []
            for item in candidates[:SELECT_TOP]:
                who = " ".join(filter(None, [getattr(item["sender"], "first_name", None),
                                            getattr(item["sender"], "last_name", None)])) or "Участник"
                options.append(f'- [{item["category"]}, приоритет {item["score"]}] {who}: «{item["text"][:500]}»')
            parts.append("Кандидаты из потока. Выбранное для ответа сообщение указано отдельно; не отвечай на остальные:\n"
                         + "\n".join(options))
        parts.append(f"Ответь на выбранное сообщение{f' ({name})' if name else ''}:\n«{text[:1500]}»")
        persona = ""
        if self._persona:
            try:
                persona = (self._persona() or "").strip()
            except Exception:
                persona = ""
        system = (persona + "\n\n" if persona else "") + RULES
        user_prompt = "\n\n".join(parts)
        previous = self._replies.setdefault(chat_id, deque(maxlen=30))
        if previous:
            user_prompt += "\n\nТы уже писал это, не повторяй ни мысль, ни начало:\n" + "\n".join(list(previous)[-8:])
        # Повтор или запрещённые слова — одна попытка переписать; без ответа человека не оставляем.
        for _ in range(2):
            try:
                raw = await asyncio.wait_for(self._ask(system, user_prompt, MAX_REPLY_CHARS * 2),
                                             timeout=LLM_TIMEOUT)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning("autoreply generation failed chat=%s: %s", chat_id, type(exc).__name__)
                return ""
            answer = clean_reply(raw)
            if not answer:
                return ""
            if not has_banned(answer) and not is_repetitive(answer, previous):
                previous.append(answer)
                return answer
            user_prompt += ("\n\nЧерновик отклонён как повтор. Напиши совсем по-другому: "
                            + strip_banned(answer)[:300])
        answer = strip_banned(answer)
        if answer:
            previous.append(answer)
        return answer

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
                who = "Кумар"
            else:
                sender = getattr(m, "sender", None)
                who = getattr(sender, "first_name", None) or "Собеседник"
            lines.append(f"{who}: {body[:CONTEXT_CHARS]}")
        return lines
