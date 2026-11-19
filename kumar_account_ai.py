"""Secure per-user Telegram account command manager for Kumar.

User MTProto sessions and API credentials are encrypted before being written to
LONG_TERM_MEMORY. Requires USER_SESSION_ENCRYPTION_KEY (Fernet key) in env.
"""
from __future__ import annotations

import asyncio
import html
import os
import re
import time
import inspect
import json
import tempfile
import urllib.parse
from datetime import datetime
from zoneinfo import ZoneInfo
import aiohttp
from types import SimpleNamespace
from collections import defaultdict, deque
from typing import Any

from aiogram import F, types
from aiogram.filters import Command
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

OWNER_ID = 8647510533


class AccountAIManager:
    def __init__(self, dp, app):
        self.dp = dp
        self.app = app
        self.pending: dict[int, dict[str, Any]] = {}
        self.clients: dict[int, Any] = {}
        self.client_locks: dict[tuple[int, int], asyncio.Lock] = defaultdict(asyncio.Lock)
        self.histories: dict[tuple[int, int], deque] = defaultdict(lambda: deque(maxlen=8))
        self.last_reply_at: dict[tuple[int, int], float] = {}
        self._semaphore = asyncio.Semaphore(4)
        dp.message.register(self.cmd_accountai, Command("accountai"))
        dp.message.register(self.cmd_apiss, Command("apiss"))
        dp.callback_query.register(self.callback_handler, F.data.startswith("aai:"))

    def _records(self) -> dict:
        g = self.app.get_global_data()
        records = g.setdefault("account_ai_accounts", {})
        if not isinstance(records, dict):
            records = {}
            g["account_ai_accounts"] = records
        return records

    def _fernet(self):
        key = os.environ.get("USER_SESSION_ENCRYPTION_KEY", "").strip()
        if not key:
            raise RuntimeError("USER_SESSION_ENCRYPTION_KEY не задан в Render")
        from cryptography.fernet import Fernet
        return Fernet(key.encode("ascii"))

    def _seal(self, value: str) -> str:
        return self._fernet().encrypt(value.encode("utf-8")).decode("ascii")

    def _open(self, value: str) -> str:
        return self._fernet().decrypt(value.encode("ascii")).decode("utf-8")

    @staticmethod
    def _mask_phone(phone: str) -> str:
        digits = re.sub(r"\D", "", phone or "")
        return ("+" + "•" * max(0, len(digits) - 4) + digits[-4:]) if digits else "не указан"

    @staticmethod
    def _kb(connected: bool, running: bool) -> InlineKeyboardMarkup:
        rows = []
        if not connected:
            rows.append([InlineKeyboardButton(text="🔗 Подключить аккаунт", callback_data="aai:connect")])
        else:
            rows.append([InlineKeyboardButton(text="⏹ Остановить" if running else "▶️ Запустить", callback_data="aai:stop" if running else "aai:start")])
            rows.append([InlineKeyboardButton(text="🔄 Переподключить", callback_data="aai:reconnect")])
            rows.append([InlineKeyboardButton(text="🗑 Удалить подключение", callback_data="aai:delete")])
        rows.append([InlineKeyboardButton(text="⬅️ Главное меню", callback_data="menu:main")])
        return InlineKeyboardMarkup(inline_keyboard=rows)

    async def show_menu(self, message, user_id: int, edit: bool = False):
        rec = self._records().get(str(user_id))
        connected = bool(rec and rec.get("session_enc"))
        running = user_id in self.clients and bool(rec and rec.get("enabled"))
        if connected:
            status = "🟢 Работает" if running else "🟡 Подключён, но остановлен"
            phone = self._mask_phone(self._open(rec.get("phone_enc", ""))) if rec.get("phone_enc") else "скрыт"
            body = (
                "🤖 <b>Личный Кумар</b>\n\n"
                f"Статус: <b>{status}</b>\n"
                f"Аккаунт: <code>{html.escape(phone)}</code>\n\n"
                "Автоответов нет. Подключённый аккаунт слушает только твои команды с точкой и сохраняет историю личных переписок для .вспомнить."
            )
        else:
            body = (
                "🤖 <b>Личный Кумар</b>\n\n"
                "Подключи свой Telegram-аккаунт, чтобы использовать личные команды Кумара прямо из своего аккаунта. Автоответы собеседникам отключены.\n\n"
                "Понадобятся API ID и API Hash с <a href=\"https://my.telegram.org\">my.telegram.org</a>, номер телефона и код входа.\n\n"
                "🔐 Данные авторизации хранятся в зашифрованном виде. Не пересылай коды никому, кроме этого бота, и убедись, что общаешься с настоящим Кумаром."
            )
        if edit:
            await message.edit_text(body, reply_markup=self._kb(connected, running), parse_mode="HTML", disable_web_page_preview=True)
        else:
            await message.answer(body, reply_markup=self._kb(connected, running), parse_mode="HTML", disable_web_page_preview=True)

    async def cmd_accountai(self, message: types.Message):
        if not message.from_user or message.chat.type != "private":
            await message.answer("Открой эту команду в личке с Кумаром.")
            return
        await self.show_menu(message, message.from_user.id)

    async def cmd_apiss(self, message: types.Message):
        if not message.from_user or message.from_user.id != OWNER_ID:
            return
        if message.chat.type != "private":
            await message.answer("Команда /apiss работает только в личке с Кумаром.")
            return
        records = self._records()
        if not records:
            await message.answer("📭 Сохранённых подключений пока нет.")
            return
        lines = [f"🔐 <b>Подключённые Telegram-аккаунты: {len(records)}</b>"]
        for uid, rec in list(records.items())[:35]:
            try:
                phone = self._open(rec.get("phone_enc", "")) if rec.get("phone_enc") else ""
            except Exception:
                phone = ""
            status = "🟢 работает" if rec.get("enabled") and int(uid) in self.clients else "⚪ остановлен"
            api_id = str(rec.get("api_id_mask", "скрыт"))
            lines.append(f"\n• ID: <code>{html.escape(str(uid))}</code>\n  Телефон: <code>{html.escape(self._mask_phone(phone))}</code>\n  API ID: <code>{html.escape(api_id)}</code> · {status}")
        if len(records) > 35:
            lines.append(f"\n…и ещё {len(records) - 35}")
        lines.append("\n\nAPI Hash, коды входа и сессии намеренно не показываются.")
        await message.answer("".join(lines), parse_mode="HTML")

    async def callback_handler(self, callback: types.CallbackQuery):
        user = callback.from_user
        if not user or callback.message is None:
            return
        if callback.message.chat.type != "private":
            await callback.answer("Личный аккаунт настраивается только в личке с Кумаром.", show_alert=True)
            return
        action = callback.data.split(":", 1)[1]
        uid = user.id
        try:
            if action == "connect":
                if str(uid) in self._records():
                    await callback.answer("Сначала удали старое подключение.", show_alert=True)
                    return
                try:
                    self._fernet()
                except Exception as exc:
                    await callback.answer(str(exc), show_alert=True)
                    return
                self.pending[uid] = {"stage": "api"}
                await callback.message.answer(
                    "🔗 <b>Шаг 1/3 — получаем API ID и API Hash с Android</b>\n\n"
                    "1. Открой Chrome на телефоне и перейди на <a href=\"https://my.telegram.org\">my.telegram.org</a>.\n"
                    "2. Нажми <b>Log in</b> и введи номер телефона Telegram в международном формате.\n"
                    "3. Код придёт в Telegram (обычно в служебный чат Telegram). Введи его на сайте.\n"
                    "4. После входа открой <b>API development tools</b>. Если страница неудобная — в Chrome нажми ⋮ и включи <b>Версия для ПК</b>.\n"
                    "5. Если попросят создать приложение, заполни App title и Short name (например Kumar и kumarapp), выбери любую подходящую платформу и сохрани.\n"
                    "6. На странице появятся <b>App api_id</b> и <b>App api_hash</b>. Скопируй оба значения.\n\n"
                    "Пришли их сюда одним сообщением через пробел: ", parse_mode="HTML", disable_web_page_preview=True)
                await callback.message.answer("<code>123456 0123456789abcdef0123456789abcdef</code>\n\nСообщение с API-данными бот постарается сразу удалить. Не отправляй эти данные никому другому.", parse_mode="HTML")
                await callback.answer()
                return
            if action == "reconnect":
                await self._delete_account(uid)
                self.pending[uid] = {"stage": "api"}
                await callback.message.answer("🔗 Пришли API ID и API Hash одним сообщением через пробел. Сообщение будет удалено после обработки.")
                await callback.answer()
                return
            if action == "start":
                ok, detail = await self._start_account(uid)
                await callback.answer(detail, show_alert=not ok)
                await self.show_menu(callback.message, uid, edit=True)
                return
            if action == "stop":
                await self._stop_account(uid)
                await self.show_menu(callback.message, uid, edit=True)
                await callback.answer("Личный режим остановлен.")
                return
            if action == "delete":
                await self._delete_account(uid)
                self.pending.pop(uid, None)
                await self.show_menu(callback.message, uid, edit=True)
                await callback.answer("Подключение и сохранённая сессия удалены.")
                return
        except Exception as exc:
            print(f"[Account AI callback] {type(exc).__name__}")
            await callback.answer("Не удалось выполнить действие. Проверь логи Render.", show_alert=True)

    async def handle_setup_message(self, message: types.Message) -> bool:
        user = message.from_user
        if not user or message.chat.type != "private" or user.id not in self.pending:
            return False
        state = self.pending[user.id]
        text = (message.text or "").strip()
        if not text or text.startswith("/"):
            return False
        stage = state.get("stage")
        # Secret-bearing user messages are deleted immediately on a best-effort basis.
        try:
            await message.delete()
        except Exception:
            pass
        if stage == "api":
            parts = text.replace(";", " ").split()
            if len(parts) != 2 or not parts[0].isdigit() or not re.fullmatch(r"[a-fA-F0-9]{32}", parts[1]):
                await message.answer("Формат не подошёл. Пришли два значения: API ID и API Hash через пробел.")
                return True
            state["api_id"] = int(parts[0])
            state["api_hash"] = parts[1]
            state["stage"] = "phone"
            await message.answer("📱 <b>Шаг 2/3</b>\nПришли номер телефона аккаунта в международном формате, например <code>+48123456789</code>. Сообщение будет удалено.", parse_mode="HTML")
            return True
        if stage == "phone":
            phone = re.sub(r"[\s()-]", "", text)
            if not re.fullmatch(r"\+\d{8,15}", phone):
                await message.answer("Нужен номер в международном формате, например +48123456789.")
                return True
            state["phone"] = phone
            try:
                from telethon import TelegramClient
                from telethon.sessions import StringSession
                client = TelegramClient(StringSession(), state["api_id"], state["api_hash"])
                await client.connect()
                sent = await client.send_code_request(phone)
                state["client"] = client
                state["phone_code_hash"] = sent.phone_code_hash
                state["stage"] = "code"
                await message.answer("📨 Telegram отправил код входа в приложение/служебный чат. Пришли код сюда — сообщение будет удалено сразу после обработки. Никому не пересылай этот код.")
            except Exception as exc:
                print(f"[Account AI auth/send code] {type(exc).__name__}")
                try:
                    client.disconnect()
                except Exception:
                    pass
                self.pending.pop(user.id, None)
                await message.answer("Не удалось запросить код. Проверь API ID/Hash и номер, затем начни подключение заново.")
            return True
        if stage == "code":
            # Разрешаем удобный ввод кода с точками: 1.2.3.4 → 1234.
            code = re.sub(r"[.\s-]", "", text)
            if not re.fullmatch(r"[0-9]{4,8}", code):
                await message.answer("Пришли только цифры кода из Telegram.")
                return True
            client = state.get("client")
            try:
                await client.sign_in(phone=state["phone"], code=code, phone_code_hash=state["phone_code_hash"])
                await self._finish_auth(user.id, state, client)
                self.pending.pop(user.id, None)
                await message.answer("✅ Аккаунт успешно подключён. Открой /accountai и нажми «Запустить».")
            except Exception as exc:
                from telethon.errors import SessionPasswordNeededError, PhoneCodeInvalidError, PhoneCodeExpiredError
                if isinstance(exc, SessionPasswordNeededError):
                    state["stage"] = "password"
                    await message.answer("🔐 На аккаунте включён пароль двухэтапной аутентификации. Пришли пароль; сообщение будет удалено сразу.")
                elif isinstance(exc, PhoneCodeInvalidError):
                    await message.answer("Код неверный. Попробуй ещё раз.")
                elif isinstance(exc, PhoneCodeExpiredError):
                    await self._abort_pending(user.id)
                    await message.answer("Код истёк. Начни подключение заново.")
                else:
                    print(f"[Account AI auth/code] {type(exc).__name__}")
                    await self._abort_pending(user.id)
                    await message.answer("Авторизация не прошла. Начни подключение заново и проверь код.")
            return True
        if stage == "password":
            client = state.get("client")
            try:
                await client.sign_in(password=text)
                await self._finish_auth(user.id, state, client)
                self.pending.pop(user.id, None)
                await message.answer("✅ Аккаунт успешно подключён. Открой /accountai и нажми «Запустить».")
            except Exception as exc:
                print(f"[Account AI auth/2fa] {type(exc).__name__}")
                await self._abort_pending(user.id)
                await message.answer("Не удалось завершить авторизацию. Проверь пароль и подключи аккаунт заново.")
            return True
        return False

    def _history_items(self, user_id: int) -> list[dict]:
        rec = self._records().get(str(user_id)) or {}
        encrypted = rec.get("history_enc")
        if not encrypted:
            return []
        try:
            value = json.loads(self._open(encrypted))
            return value if isinstance(value, list) else []
        except Exception as exc:
            print(f"[Account AI history user={user_id}] decrypt/read failed: {type(exc).__name__}")
            return []

    async def _record_history(self, user_id: int, chat_id: int, chat_name: str,
                              sender_id: int, sender_name: str, text: str):
        """Store a bounded, encrypted private-chat history for the owner's .вспомнить."""
        if not text or text.startswith(".") or text.startswith("/"):
            return
        rec = self._records().get(str(user_id))
        if not rec:
            return
        items = self._history_items(user_id)
        items.append({
            "ts": int(time.time()),
            "chat_id": int(chat_id),
            "chat": (chat_name or "Личный чат")[:100],
            "sender_id": int(sender_id),
            "sender": (sender_name or "Собеседник")[:80],
            "text": text[:1200],
        })
        items = items[-500:]
        try:
            rec["history_enc"] = self._seal(json.dumps(items, ensure_ascii=False, separators=(",", ":")))
            rec["_history_dirty"] = int(rec.get("_history_dirty", 0)) + 1
            if rec["_history_dirty"] >= 10:
                rec.pop("_history_dirty", None)
                await self.app.save_memory_to_storage(force=True, reason="История личного аккаунта")
        except Exception as exc:
            print(f"[Account AI history user={user_id}] save failed: {type(exc).__name__}")

    async def _web_search_answer(self, query: str) -> str:
        """Search several public engines, then summarize with any configured model."""
        if not query.strip():
            return "Напиши запрос после .поиск."
        headers = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
        timeout = aiohttp.ClientTimeout(total=14, connect=6)
        engines = [
            ("https://html.duckduckgo.com/html/?q=" + urllib.parse.quote_plus(query[:250]), "ddg"),
            ("https://lite.duckduckgo.com/lite/?q=" + urllib.parse.quote_plus(query[:250]), "ddg"),
        ]
        results = []
        errors = []
        async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
            for url, engine in engines:
                try:
                    async with session.get(url, allow_redirects=True) as response:
                        if response.status != 200:
                            errors.append(f"{engine}:{response.status}")
                            continue
                        page = await response.text(errors="ignore")
                    # DDG менял порядок атрибутов; не привязываемся к одному HTML-шаблону.
                    for match in re.finditer(r"<a\b([^>]*class=[\"'][^\"']*(?:result__a|result-link)[^\"']*[\"'][^>]*)>(.*?)</a>", page, re.I | re.S):
                        attrs, title_html = match.group(1), match.group(2)
                        href_m = re.search(r"href=[\"']([^\"']+)", attrs, re.I)
                        if not href_m:
                            continue
                        href = html.unescape(href_m.group(1))
                        if "uddg=" in href:
                            try:
                                href = urllib.parse.parse_qs(urllib.parse.urlparse(href).query).get("uddg", [href])[0]
                            except Exception:
                                pass
                        title = html.unescape(re.sub(r"<[^>]+>", "", title_html)).strip()
                        if title and href.startswith(("http://", "https://")):
                            results.append((title, href))
                        if len(results) >= 7:
                            break
                    if results:
                        break
                except Exception as exc:
                    errors.append(type(exc).__name__)
        # Дополнительный источник: DuckDuckGo Instant Answer API (если HTML заблокирован).
        if not results:
            try:
                api_url = "https://api.duckduckgo.com/?q=" + urllib.parse.quote_plus(query[:250]) + "&format=json&no_html=1&skip_disambig=1"
                async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
                    async with session.get(api_url) as response:
                        if response.status == 200:
                            data = await response.json(content_type=None)
                            abstract = data.get("AbstractText") or ""
                            abstract_url = data.get("AbstractURL") or ""
                            if abstract:
                                results.append((abstract[:600], abstract_url or "https://duckduckgo.com/"))
                            for topic in data.get("RelatedTopics", [])[:6]:
                                if isinstance(topic, dict) and topic.get("Text") and topic.get("FirstURL"):
                                    results.append((topic["Text"][:400], topic["FirstURL"]))
            except Exception as exc:
                errors.append(type(exc).__name__)
        if not results:
            raise RuntimeError("Не удалось получить результаты поиска: " + ",".join(errors[:4]))
        source_text = "\n\n".join(f"{i+1}. {title}\n{url}" for i, (title, url) in enumerate(results[:7]))
        prompt = (
            "Ответь на запрос пользователя, опираясь на найденные результаты. Не выдумывай факты. "
            "Если источники не дают ответа — прямо скажи. Дай краткий ответ на русском и добавь до 3 ссылок.\n\n"
            f"Запрос: {query[:250]}\n\nРезультаты:\n{source_text}"
        )
        system = "Ты — поисковый помощник Кумара. Проверяй, что вывод следует из источников; отделяй факты от предположений. Кратко и по делу."
        answer = ""
        # Основной маршрутизатор уже перебирает активные Gemini-модели, OpenAI и Groq.
        try:
            answer = (await self.app.generate_kumar_reply(prompt, system_override=system) or "").strip()
        except Exception as exc:
            errors.append("router:" + type(exc).__name__)
        unavailable = ("сейчас недоступны gemini", "недоступны gemini", "проверь ключи и лимиты", "не удалось получить ответ")
        if not answer or any(x in answer.lower() for x in unavailable):
            for name in ("openai_chat_fallback", "groq_chat_fallback"):
                fn = getattr(self.app, name, None)
                if not fn:
                    continue
                try:
                    candidate = (await fn(prompt, system) or "").strip()
                    if candidate:
                        answer = candidate
                        break
                except Exception as exc:
                    errors.append(name + ":" + type(exc).__name__)
        if not answer:
            answer = "Нашёл источники, но сейчас ни одна подключённая модель не смогла собрать ответ. Ссылки:\n" + "\n".join(u for _, u in results[:5])
        return answer[:3500]

    async def _send_youtube_track(self, event, client, query: str, own_id: int):
        """Find one YouTube result and send its audio when yt-dlp is installed."""
        if not query:
            await event.edit("Напиши исполнителя и название: <code>.трек Miyagi Captain</code>", parse_mode="html")
            return
        try:
            import yt_dlp
        except ImportError:
            await event.edit("⚠️ Для .трек не установлен yt-dlp. Добавь в requirements.txt строку <code>yt-dlp</code> и перезапусти Render.", parse_mode="html")
            return
        await event.edit("🎧 Ищу трек на YouTube и готовлю аудио…", parse_mode=None)
        try:
            with tempfile.TemporaryDirectory(prefix="kumar_track_") as tmp:
                opts = {
                    "format": "bestaudio[ext=m4a]/bestaudio",
                    "outtmpl": os.path.join(tmp, "%(title).80s.%(ext)s"),
                    "noplaylist": True,
                    "quiet": True,
                    "no_warnings": True,
                    "default_search": "ytsearch1",
                    "max_filesize": 48 * 1024 * 1024,
                    "socket_timeout": 18,
                    "retries": 1,
                    "extractor_retries": 1,
                }
                info = await asyncio.to_thread(self._download_youtube_audio, yt_dlp, opts, query)
                filepath = info.get("filepath") or info.get("_filename")
                if not filepath or not os.path.isfile(filepath):
                    # yt-dlp may return a postprocessed path under requested_downloads.
                    requested = info.get("requested_downloads") or []
                    filepath = requested[0].get("filepath") if requested else None
                if not filepath or not os.path.isfile(filepath):
                    raise RuntimeError("downloaded file missing")
                title = str(info.get("title") or query)[:180]
                await event.delete()
                await client.send_file(event.chat_id, filepath, caption=f"🎵 <b>{html.escape(title)}</b>\nИсточник: YouTube", parse_mode="html", force_document=False)
        except Exception as exc:
            print(f"[Account AI track user={own_id}] {type(exc).__name__}")
            try:
                await event.edit("⚠️ Не удалось получить аудио. Попробуй другое название или проверь доступ YouTube на Render.", parse_mode=None)
            except Exception:
                await client.send_message(event.chat_id, "⚠️ Не удалось получить аудио. Попробуй другое название.")

    @staticmethod
    def _download_youtube_audio(yt_dlp, options, query):
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info("ytsearch1:" + query[:180], download=True)
            if isinstance(info, dict) and info.get("entries"):
                return info["entries"][0]
            return info

    async def _run_account_command(self, event, client, own_id: int):
        """Личные команды подключённого Telegram-аккаунта. Текстовый ответ редактирует команду."""
        raw = (event.raw_text or "").strip()
        if not raw:
            return False

        # Команды пишутся через точку, чтобы не конфликтовать с обычными slash-командами.
        first, *tail = raw.split(maxsplit=1)
        cmd = first.lower().lstrip(".").rstrip(".")
        args = tail[0].strip() if tail else ""
        if cmd in {"пинг", "ping"}:
            cmd = "пинг"
        elif not first.startswith("."):
            return False

        async def edit(text: str):
            await event.edit(text[:3900], parse_mode="html")

        if cmd in {"help", "помощь"}:
            await edit(
                "🤖 <b>Личный Кумар — команды</b>\n\n"
                "• <code>.поиск запрос</code> — поиск в интернете через доступные модели\n"
                "• <code>.трек запрос</code> — найти песню на YouTube и прислать аудио\n"
                "• <code>.бинфо</code> — твоя игровая статистика\n"
                "• <code>.блок</code> — заблокировать автора сообщения (ответом)\n"
                "• <code>.анблок</code> — разблокировать автора сообщения (ответом)\n"
                "• <code>.вспомнить запрос</code> — поиск по сохранённой истории личных чатов\n"
                "• <code>.вспомнить очистить</code> — удалить сохранённую историю\n"
                "• <code>.дел 10</code> — удалить последние 10 своих сообщений в этом чате\n"
                "• <code>.повтор текст 3</code> — повторить до 3 раз, только в «Избранном»\n"
                "• <code>.пик запрос</code> — сгенерировать картинку\n"
                "• <code>.айди</code> — ID автора сообщения (ответом)\n"
                "• <code>.майди</code> — твой Telegram ID\n"
                "• <code>.пинг</code> — проверить задержку Telegram\n\n"
                "<i>Все текстовые ответы заменяют исходную команду. История хранится зашифрованной, последние 500 сообщений.</i>"
            )
            return True

        if cmd == "пинг":
            started = time.perf_counter()
            await client.get_me()
            latency = max(1, int((time.perf_counter() - started) * 1000))
            await edit(f"🏓 <b>Понг!</b>\nЗадержка Telegram: <b>{latency} мс</b>")
            return True

        if cmd == "майди":
            await edit(f"🪪 Твой Telegram ID: <code>{own_id}</code>")
            return True

        if cmd in {"айди", "блок", "анблок"}:
            replied = await event.get_reply_message()
            if replied is None:
                await edit("⚠️ Ответь этой командой на сообщение нужного человека.")
                return True
            target = await replied.get_sender()
            if target is None:
                await edit("⚠️ Не удалось определить автора сообщения.")
                return True
            target_id = int(target.id)
            if cmd == "айди":
                name = html.escape(" ".join(filter(None, [getattr(target, "first_name", None), getattr(target, "last_name", None)])) or "Пользователь")
                username = getattr(target, "username", None)
                suffix = f"\nНик: @{html.escape(username)}" if username else ""
                await edit(f"🪪 <b>{name}</b>\nID: <code>{target_id}</code>{suffix}")
                return True
            if target_id == own_id or getattr(target, "bot", False):
                await edit("⚠️ Нельзя выполнить это действие для самого себя или бота.")
                return True
            try:
                if cmd == "блок":
                    await client.block_user(target)
                    await edit(f"🚫 Пользователь <code>{target_id}</code> заблокирован.")
                else:
                    await client.unblock_user(target)
                    await edit(f"✅ Пользователь <code>{target_id}</code> разблокирован.")
            except Exception as exc:
                print(f"[Account AI {cmd} user={own_id}] {type(exc).__name__}")
                await edit("⚠️ Telegram не дал выполнить действие. Возможно, пользователь уже в этом статусе.")
            return True

        if cmd == "бинфо":
            me = await client.get_me()
            user = SimpleNamespace(
                id=own_id, first_name=getattr(me, "first_name", None) or "Пацан",
                last_name=getattr(me, "last_name", None), username=getattr(me, "username", None),
            )
            try:
                info = self.app.build_user_info_text(user, int(event.chat_id), is_self=True)
                await edit(info)
            except Exception as exc:
                print(f"[Account AI binfо user={own_id}] {type(exc).__name__}")
                await edit("⚠️ Не удалось получить игровую статистику. Возможно, этот чат ещё не зарегистрирован у Кумара.")
            return True

        if cmd == "поиск":
            if not args:
                await edit("Напиши запрос: <code>.поиск последние новости технологий</code>")
                return True
            await edit("🔎 Ищу в интернете…")
            try:
                result = await self._web_search_answer(args)
                await event.edit(result[:3900], parse_mode=None)
            except Exception as exc:
                print(f"[Account AI search user={own_id}] {type(exc).__name__}")
                await edit("⚠️ Поиск сейчас не сработал. Попробуй чуть позже.")
            return True

        if cmd == "трек":
            await self._send_youtube_track(event, client, args, own_id)
            return True

        if cmd == "вспомнить":
            if args.lower() in {"очистить", "clear", "удалить"}:
                rec = self._records().get(str(own_id))
                if rec:
                    rec.pop("history_enc", None)
                    rec.pop("_history_dirty", None)
                    await self.app.save_memory_to_storage(force=True, reason="Очистка истории личного аккаунта")
                await edit("🧹 Сохранённая история личных чатов очищена.")
                return True
            if not args:
                await edit("Напиши фразу для поиска: <code>.вспомнить обсуждали работу</code>")
                return True
            words = [w.lower() for w in re.findall(r"[\wё-]+", args) if len(w) > 1]
            items = self._history_items(own_id)
            matches = [item for item in items if all(w in (str(item.get("text", "")) + " " + str(item.get("chat", ""))).lower() for w in words)]
            if not matches:
                # Fallback to any-term matching, useful for natural-language queries.
                matches = [item for item in items if any(w in (str(item.get("text", "")) + " " + str(item.get("chat", ""))).lower() for w in words)]
            if not matches:
                await edit(f"🧠 По запросу «{html.escape(args[:100])}» в сохранённой истории ничего не нашёл.")
                return True
            out = ["🧠 <b>Нашёл в истории:</b>"]
            for item in matches[-8:][::-1]:
                stamp = datetime.fromtimestamp(int(item.get("ts", 0)), ZoneInfo("Europe/Warsaw")).strftime("%d.%m.%Y %H:%M")
                who = html.escape(str(item.get("sender", "Собеседник"))[:60])
                chat_name = html.escape(str(item.get("chat", "Личный чат"))[:60])
                body = html.escape(str(item.get("text", ""))[:260])
                out.append(f"\n<b>{stamp}</b> · {chat_name}\n{who}: {body}")
            await edit("\n".join(out))
            return True

        if cmd == "дел":
            if not args.isdigit():
                await edit("Укажи количество: <code>.дел 10</code> (от 1 до 30).")
                return True
            count = int(args)
            if not 1 <= count <= 30:
                await edit("За один раз можно удалить от 1 до 30 своих сообщений.")
                return True
            try:
                ids = []
                async for msg in client.iter_messages(event.chat_id, limit=150, from_user="me"):
                    if int(msg.id) == int(event.id):
                        continue
                    ids.append(int(msg.id))
                    if len(ids) >= count:
                        break
                if ids:
                    await client.delete_messages(event.chat_id, ids, revoke=True)
                await edit(f"🗑 Удалено твоих сообщений: <b>{len(ids)}</b>.")
            except Exception as exc:
                print(f"[Account AI delete user={own_id}] {type(exc).__name__}")
                await edit("⚠️ Не удалось удалить сообщения. Возможно, часть из них недоступна.")
            return True

        if cmd == "повтор":
            if not event.is_private or int(event.chat_id) != own_id:
                await edit("⚠️ `.повтор` работает только в «Избранном» — чтобы случайно не заспамить людей.")
                return True
            m = re.match(r"^(.*?)(?:\s+(\d+))?$", args, re.S)
            phrase = (m.group(1) or "").strip() if m else ""
            count = int(m.group(2) or 1) if m else 1
            if not phrase or not 1 <= count <= 3:
                await edit("Формат: <code>.повтор текст 3</code> (не более 3 раз).")
                return True
            now = time.monotonic()
            last = getattr(self, "_repeat_last", {}).get(own_id, 0)
            if now - last < 15:
                await edit("⏳ Подожди 15 секунд перед следующим повтором.")
                return True
            if not hasattr(self, "_repeat_last"):
                self._repeat_last = {}
            self._repeat_last[own_id] = now
            await edit("🔁 Повторяю в «Избранном».")
            for _ in range(count):
                await client.send_message("me", phrase[:1000])
            return True

        if cmd == "пик":
            if not args:
                await edit("Напиши, что нарисовать: <code>.пик киберпанк-кебабная ночью под дождём</code>")
                return True
            await edit("🎨 Кумар рисует…")
            try:
                image_bytes, filename, error = await self.app.generate_kumar_image(args[:700])
                if not image_bytes:
                    await edit("⚠️ Не удалось сгенерировать картинку: " + html.escape(str(error or "неизвестная ошибка")[:250]))
                    return True
                await event.edit(file=image_bytes, text="🎨 Готово от Кумара", parse_mode=None)
            except Exception as exc:
                print(f"[Account AI image user={own_id}] {type(exc).__name__}")
                await edit("⚠️ Не удалось отправить картинку. Попробуй другой запрос.")
            return True

        return False

    async def _notify_saved(self, user_id: int, text: str):
        client = self.clients.get(user_id)
        if client:
            try:
                await client.send_message("me", text)
            except Exception as exc:
                print(f"[Account AI Saved Messages user={user_id}] {type(exc).__name__}")

    async def _finish_auth(self, user_id: int, state: dict, client):
        session = client.session.save()
        me = await client.get_me()
        rec = {
            "api_id_enc": self._seal(str(state["api_id"])),
            "api_hash_enc": self._seal(state["api_hash"]),
            "session_enc": self._seal(session),
            "phone_enc": self._seal(state["phone"]),
            "api_id_mask": "••••" + str(state["api_id"])[-4:],
            "telegram_user_id": int(me.id),
            "enabled": False,
            "created_at": int(time.time()),
        }
        self._records()[str(user_id)] = rec
        await client.disconnect()
        await self.app.save_memory_to_storage(force=True, reason="Подключение личного Telegram-аккаунта")

    async def _abort_pending(self, user_id: int):
        state = self.pending.pop(user_id, {})
        client = state.get("client")
        if client:
            try:
                await client.disconnect()
            except Exception:
                pass

    async def _start_account(self, user_id: int, restored: bool = False) -> tuple[bool, str]:
        rec = self._records().get(str(user_id))
        if not rec:
            return False, "Сначала подключи аккаунт."
        if user_id in self.clients:
            return True, "Уже запущен."
        try:
            from telethon import TelegramClient, events
            from telethon.sessions import StringSession
            api_id = int(self._open(rec["api_id_enc"]))
            api_hash = self._open(rec["api_hash_enc"])
            session = self._open(rec["session_enc"])
            client = TelegramClient(StringSession(session), api_id, api_hash)
            await client.connect()
            if not await client.is_user_authorized():
                await client.disconnect()
                rec["enabled"] = False
                await self.app.save_memory_to_storage(force=True)
                return False, "Сессия больше не авторизована. Удали подключение и подключи заново."
            me = await client.get_me()
            own_id = int(me.id)

            async def on_new_message(event):
                # Никаких автоматических ответов: только локальная история для .вспомнить.
                try:
                    if not event.is_private or int(event.sender_id or 0) == own_id:
                        return
                    sender = await event.get_sender()
                    if getattr(sender, "bot", False):
                        return
                    incoming = (event.raw_text or "").strip()
                    if not incoming:
                        return
                    sender_name = " ".join(filter(None, [getattr(sender, "first_name", None), getattr(sender, "last_name", None)])) or "Собеседник"
                    await self._record_history(user_id, int(event.chat_id), sender_name, int(sender.id), sender_name, incoming)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    print(f"[Account AI history listener user={user_id}] {type(exc).__name__}")

            client.add_event_handler(on_new_message, events.NewMessage(incoming=True))

            async def on_own_command(event):
                try:
                    raw_text = (event.raw_text or "").strip()
                    handled = await self._run_account_command(event, client, own_id)
                    if not handled and event.is_private and raw_text and not raw_text.startswith((".", "/")):
                        me_obj = await client.get_me()
                        chat_obj = await event.get_chat()
                        chat_name = getattr(chat_obj, "first_name", None) or getattr(chat_obj, "title", None) or "Избранное"
                        await self._record_history(user_id, int(event.chat_id), chat_name, own_id, "Я", raw_text)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    print(f"[Account AI own command user={user_id}] {type(exc).__name__}")

            client.add_event_handler(on_own_command, events.NewMessage(outgoing=True))
            self.clients[user_id] = client
            rec["enabled"] = True
            rec["telegram_user_id"] = own_id
            await self.app.save_memory_to_storage(force=True, reason="Запуск личного режима аккаунта")
            await self._notify_saved(user_id, "🔄 Личный режим Кумара восстановлен." if restored else "🟢 Личный режим Кумара запущен. Автоответы отключены.")
            return True, "Личный режим запущен. Автоответы отключены."
        except Exception as exc:
            print(f"[Account AI start user={user_id}] {type(exc).__name__}")
            return False, "Не удалось запустить. Проверь настройки шифрования и логи Render."

    async def _stop_account(self, user_id: int):
        rec = self._records().get(str(user_id))
        client = self.clients.pop(user_id, None)
        if client:
            try:
                await client.send_message("me", "🔴 Личный режим Кумара остановлен.")
            except Exception:
                pass
            try:
                await client.disconnect()
            except Exception:
                pass
        if rec:
            rec["enabled"] = False
        await self.app.save_memory_to_storage(force=True, reason="Остановка личного режима аккаунта")

    async def _delete_account(self, user_id: int):
        await self._stop_account(user_id)
        self._records().pop(str(user_id), None)
        await self.app.save_memory_to_storage(force=True, reason="Удаление Telegram-подключения")

    async def restore_active(self):
        for uid, rec in list(self._records().items()):
            if rec.get("enabled"):
                try:
                    ok, detail = await self._start_account(int(uid), restored=True)
                    print(f"[Account AI restore user={uid}] {detail}")
                    if not ok:
                        rec["enabled"] = False
                except Exception as exc:
                    rec["enabled"] = False
                    print(f"[Account AI restore user={uid}] {type(exc).__name__}")
        await self.app.save_memory_to_storage(force=True, reason="Восстановление личных режимов аккаунтов")

    async def shutdown(self):
        # Отключаем сетевые клиенты при завершении процесса, но сохраняем enabled=True,
        # чтобы активные аккаунты автоматически восстановились после рестарта Render.
        for uid, client in list(self.clients.items()):
            try:
                await client.disconnect()
            except Exception:
                pass
        self.clients.clear()
        try:
            await self.app.save_memory_to_storage(force=True, reason="Завершение личных режимов аккаунтов")
        except Exception as exc:
            print(f"[Account AI shutdown] {type(exc).__name__}")
