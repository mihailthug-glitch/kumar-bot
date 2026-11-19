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
from types import SimpleNamespace
from collections import defaultdict
from typing import Any

from aiogram import F, types
from aiogram.filters import Command
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from kumar_account_tools import web_search, send_track, recall, ask_llm

OWNER_ID = 8647510533
FLOOD_MAX = 50
KNOWN_COMMANDS = {"help", "помощь", "пинг", "ping", "майди", "айди", "блок", "анблок", "бинфо", "поиск", "трек",
                  "вспомнить", "флуд", "дел", "пик", "кратко", "контакт", "запомни", "сравни", "статус"}


class AccountAIManager:
    def __init__(self, dp, app):
        self.dp = dp
        self.app = app
        self.pending: dict[int, dict[str, Any]] = {}
        self.started_at: dict[int, float] = {}
        self.cmd_count: dict[int, int] = defaultdict(int)
        self.clients: dict[int, Any] = {}
        self.client_locks: dict[tuple[int, int], asyncio.Lock] = defaultdict(asyncio.Lock)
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
                "Автоответов нет. Подключённый аккаунт слушает только твои команды с точкой. Список команд: <code>.помощь</code>"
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
            client = None
            try:
                from telethon import TelegramClient
                from telethon.sessions import StringSession
                client = TelegramClient(StringSession(), state["api_id"], state["api_hash"])
                await client.connect()
                sent = await client.send_code_request(phone)
                state["client"] = client
                state["phone_code_hash"] = sent.phone_code_hash
                state["stage"] = "code"
                await message.answer("📨 Telegram отправил код входа в приложение/служебный чат. Пришли код сюда ОБЯЗАТЕЛЬНО через точки, например: <code>1.2.3.4</code>. Сообщение будет удалено сразу после обработки. Никому не пересылай этот код.", parse_mode="HTML")
            except Exception as exc:
                print(f"[Account AI auth/send code] {type(exc).__name__}")
                try:
                    if client:
                        await client.disconnect()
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

    async def _flood(self, event, client, args: str):
        """.флуд текст кол-во — отправляет текст N раз в текущий чат от имени аккаунта."""
        from telethon.errors import FloodWaitError

        m = re.match(r"^(.+?)\s+(\d+)$", args or "", re.S)
        if not m:
            await event.edit("Формат: <code>.флуд текст 20</code>", parse_mode="html")
            return
        phrase = m.group(1).strip()[:1000]
        count = int(m.group(2))
        if not 1 <= count <= FLOOD_MAX:
            await event.edit(f"Количество должно быть от 1 до {FLOOD_MAX}.", parse_mode="html")
            return
        chat_id = event.chat_id
        try:
            await event.delete()
        except Exception:
            pass
        sent = 0
        while sent < count:
            try:
                await client.send_message(chat_id, phrase)
                sent += 1
                await asyncio.sleep(0.5)  # небольшая пауза, чтобы Telegram не ограничил аккаунт
            except FloodWaitError as exc:
                if exc.seconds > 60:
                    break
                await asyncio.sleep(exc.seconds + 1)
            except Exception as exc:
                print(f"[Account AI flood] {type(exc).__name__}")
                break

    async def _contact_card(self, client, replied) -> str:
        from telethon.tl.functions.users import GetFullUserRequest
        from telethon import utils as tl_utils
        from telethon.tl.types import (UserStatusOnline, UserStatusOffline, UserStatusRecently,
                                       UserStatusLastWeek, UserStatusLastMonth, User)
        sender = await replied.get_sender()
        if sender is None:
            return "⚠️ Не удалось определить автора сообщения."
        if not isinstance(sender, User):
            title = html.escape(getattr(sender, "title", "чат"))
            return f"👥 <b>{title}</b>\nID: <code>{sender.id}</code>\n(это канал или группа, не человек)"
        name = " ".join(filter(None, [sender.first_name, sender.last_name])) or "Без имени"
        lines = [f"👤 <b>{html.escape(name)}</b>"]
        if sender.username:
            lines.append(f"Ник: @{html.escape(sender.username)}")
        lines.append(f"ID: <code>{sender.id}</code>")
        if sender.phone:
            lines.append(f"Телефон: <code>+{html.escape(sender.phone)}</code>")
        st = sender.status
        if isinstance(st, UserStatusOnline):
            seen = "онлайн"
        elif isinstance(st, UserStatusOffline):
            seen = "был(а) " + st.was_online.astimezone().strftime("%d.%m.%Y %H:%M")
        elif isinstance(st, UserStatusRecently):
            seen = "недавно"
        elif isinstance(st, UserStatusLastWeek):
            seen = "на этой неделе"
        elif isinstance(st, UserStatusLastMonth):
            seen = "в этом месяце"
        else:
            seen = "скрыто"
        lines.append(f"Был в сети: {seen}")
        flags = [n for n, v in (("бот", sender.bot), ("премиум", getattr(sender, "premium", False)),
                                ("верифицирован", sender.verified), ("в контактах", sender.contact),
                                ("взаимный контакт", sender.mutual_contact), ("скам", sender.scam)) if v]
        if flags:
            lines.append("Метки: " + ", ".join(flags))
        try:
            full = await client(GetFullUserRequest(sender))
            fu = full.full_user
            if getattr(fu, "about", None):
                lines.append("Био: " + html.escape(fu.about[:300]))
            if getattr(fu, "common_chats_count", None):
                lines.append(f"Общих чатов: {fu.common_chats_count}")
            if getattr(fu, "birthday", None):
                b = fu.birthday
                lines.append(f"День рождения: {b.day:02d}.{b.month:02d}" + (f".{b.year}" if getattr(b, "year", None) else ""))
            if getattr(fu, "blocked", False):
                lines.append("🚫 Заблокирован тобой")
        except Exception:
            pass
        return "\n".join(lines)

    async def _status_card(self, client, own_id: int) -> str:
        from telethon.tl.functions.account import GetAuthorizationsRequest
        t0 = time.perf_counter()
        me = await client.get_me()
        ping = max(1, int((time.perf_counter() - t0) * 1000))
        name = " ".join(filter(None, [me.first_name, me.last_name])) or "Без имени"
        up = int(time.time() - self.started_at.get(own_id, time.time()))
        h, rem = divmod(up, 3600)
        lines = [
            "📡 <b>Статус аккаунта</b>",
            f"Аккаунт: <b>{html.escape(name)}</b>" + (f" (@{html.escape(me.username)})" if me.username else ""),
            f"ID: <code>{own_id}</code>" + (" · ⭐ премиум" if getattr(me, "premium", False) else ""),
            "Режим Кумара: 🟢 работает",
            f"Задержка Telegram: {ping} мс",
            f"В работе с запуска: {h} ч {rem // 60} мин",
            f"Команд выполнено за сессию: {self.cmd_count.get(own_id, 0)}",
        ]
        try:
            auths = await client(GetAuthorizationsRequest())
            lines.append(f"Активных сессий Telegram: {len(auths.authorizations)}")
        except Exception:
            pass
        ai = [n for n, v in (("Groq", getattr(self.app, "GROQ_API_KEY", "")), ("OpenAI", getattr(self.app, "OPENAI_API_KEY", "")),
                             ("Gemini", getattr(self.app, "ai_client", None))) if v]
        lines.append("ИИ-источники: " + (", ".join(ai) or "нет"))
        return "\n".join(lines)

    async def _run_account_command(self, event, client, own_id: int):
        """Личные команды подключённого Telegram-аккаунта. Текстовый ответ редактирует команду."""
        raw = (event.raw_text or "").strip()
        if not raw.startswith("."):
            return False

        m_cmd = re.match(r"^\.\s*([^\s.]+)\.?\s*(.*)$", raw, re.S)
        if not m_cmd:
            return False
        cmd = m_cmd.group(1).lower()
        args = m_cmd.group(2).strip()
        if cmd in KNOWN_COMMANDS:
            self.cmd_count[own_id] += 1

        async def edit(text: str):
            try:
                await event.edit(text[:3900], parse_mode="html")
            except Exception as exc:
                if "not modified" not in str(exc).lower():
                    print(f"[Account AI edit] {type(exc).__name__}: {exc}")
                    try:
                        await event.edit(re.sub(r"<[^>]+>", "", text)[:3900], parse_mode=None)
                    except Exception:
                        pass

        if cmd in {"help", "помощь"}:
            await edit(
                "🤖 <b>Личный Кумар — команды</b>\n\n"
                "• <code>.поиск запрос</code> — поиск в интернете\n"
                "• <code>.трек запрос</code> — найти песню и прислать аудио\n"
                "• <code>.вспомнить слово</code> — поиск по всем личным перепискам (когда и с кем обсуждал)\n"
                "• <code>.вспомнить все слово</code> — то же, но ещё и по группам\n"
                "• <code>.флуд текст 20</code> — отправить текст N раз в этот чат (до 50)\n"
                "• <code>.бинфо</code> — твоя игровая статистика\n"
                "• <code>.блок</code> / <code>.анблок</code> — заблокировать / разблокировать автора сообщения (ответом)\n"
                "• <code>.дел 10</code> — удалить последние 10 своих сообщений в этом чате\n"
                "• <code>.пик запрос</code> — сгенерировать картинку\n"
                "• <code>.айди</code> — ID автора сообщения (ответом)\n"
                "• <code>.майди</code> — твой Telegram ID\n"
                "• <code>.пинг</code> — задержка Telegram\n"
                "• <code>.кратко</code> — (ответом) краткая суть длинного сообщения\n"
                "• <code>.контакт</code> — (ответом) информация о собеседнике\n"
                "• <code>.запомни</code> — (ответом) сохранить сообщение в Избранное\n"
                "• <code>.сравни А и Б</code> — сравнить два объекта\n"
                "• <code>.статус</code> — состояние подключённого аккаунта\n\n"
                "<i>Текстовые ответы заменяют исходную команду.</i>"
            )
            return True

        if cmd in {"пинг", "ping"}:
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
                from telethon.tl.functions.contacts import BlockRequest, UnblockRequest
                peer = await client.get_input_entity(target)
                if cmd == "блок":
                    await client(BlockRequest(id=peer))
                    await edit(f"🚫 Пользователь <code>{target_id}</code> заблокирован.")
                else:
                    await client(UnblockRequest(id=peer))
                    await edit(f"✅ Пользователь <code>{target_id}</code> разблокирован.")
            except Exception as exc:
                print(f"[Account AI {cmd} user={own_id}] {type(exc).__name__}: {exc}")
                await edit(f"⚠️ Telegram не дал выполнить действие: {html.escape(type(exc).__name__)}")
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
                print(f"[Account AI binfo user={own_id}] {type(exc).__name__}")
                await edit("⚠️ Не удалось получить игровую статистику. Возможно, этот чат ещё не зарегистрирован у Кумара.")
            return True

        if cmd == "поиск":
            if not args:
                await edit("Напиши запрос: <code>.поиск последние новости технологий</code>")
                return True
            await edit("🔎 Ищу в интернете…")
            try:
                result = await web_search(self.app, args)
                await event.edit(result[:3900], parse_mode=None)
            except Exception as exc:
                print(f"[Account AI search user={own_id}] {type(exc).__name__}: {exc}")
                await edit("⚠️ Поиск сейчас не сработал: " + html.escape(str(exc)[:200]))
            return True

        if cmd == "трек":
            await send_track(event, client, args)
            return True

        if cmd == "вспомнить":
            if args.lower() in {"очистить", "clear", "удалить"}:
                rec = self._records().get(str(own_id))
                if rec:
                    rec.pop("history_enc", None)
                    rec.pop("_history_dirty", None)
                    await self.app.save_memory_to_storage(force=True, reason="Очистка истории личного аккаунта")
                await edit("🧹 Старая локальная история удалена.")
                return True
            if not args:
                await edit("Напиши слово для поиска: <code>.вспомнить работа</code>")
                return True
            include_groups = args.lower().startswith("все ")
            query = args[4:].strip() if include_groups else args
            await edit("🧠 Ищу по всем перепискам…")
            try:
                await edit(await recall(client, query, own_id, include_groups=include_groups))
            except Exception as exc:
                print(f"[Account AI recall user={own_id}] {type(exc).__name__}: {exc}")
                await edit("⚠️ Поиск по перепискам не удался: " + html.escape(str(exc)[:200]))
            return True

        if cmd == "кратко":
            replied = await event.get_reply_message()
            text = (getattr(replied, "message", None) or "").strip() if replied else ""
            if not text:
                await edit("⚠️ Ответь этой командой на длинное текстовое сообщение.")
                return True
            await edit("✂️ Сжимаю…")
            try:
                out = await ask_llm(self.app, "Ты суммаризатор. Перескажи сообщение кратко на языке оригинала: "
                                    "суть в 1-4 предложениях или коротких пунктах, без вступлений.", text[:12000])
                await edit("✂️ <b>Кратко:</b>\n" + html.escape(out))
            except Exception as exc:
                await edit("⚠️ Не вышло сжать: " + html.escape(str(exc)[:200]))
            return True

        if cmd == "контакт":
            replied = await event.get_reply_message()
            if replied is None:
                await edit("⚠️ Ответь этой командой на сообщение собеседника.")
                return True
            try:
                await edit(await self._contact_card(client, replied))
            except Exception as exc:
                print(f"[Account AI contact user={own_id}] {type(exc).__name__}: {exc}")
                await edit("⚠️ Не удалось получить данные: " + html.escape(type(exc).__name__))
            return True

        if cmd == "запомни":
            replied = await event.get_reply_message()
            if replied is None:
                await edit("⚠️ Ответь этой командой на сообщение, которое надо сохранить.")
                return True
            try:
                await client.forward_messages("me", replied)
                await edit("💾 Сохранено в Избранное.")
            except Exception:
                try:
                    body = (replied.message or "").strip()
                    if not body:
                        raise ValueError("нет текста")
                    sender = await replied.get_sender()
                    who = " ".join(filter(None, [getattr(sender, "first_name", None), getattr(sender, "last_name", None)])) \
                        or getattr(sender, "title", None) or "?"
                    await client.send_message("me", f"💾 От {who}:\n\n{body}", parse_mode=None)
                    await edit("💾 Сохранено в Избранное (копией текста).")
                except Exception as exc:
                    await edit("⚠️ Не удалось сохранить: " + html.escape(str(exc)[:150] or "сообщение защищено от пересылки"))
            return True

        if cmd == "сравни":
            parts = re.split(r"\s+(?:и|vs|против|или|versus)\s+", args, maxsplit=1, flags=re.I)
            if len(parts) < 2 or not parts[0].strip() or not parts[1].strip():
                await edit("Формат: <code>.сравни iPhone 15 и Pixel 8</code>")
                return True
            a, b = parts[0].strip()[:150], parts[1].strip()[:150]
            await edit("⚖️ Сравниваю…")
            try:
                out = await ask_llm(self.app, "Ты эксперт-аналитик. Сравни два объекта на русском: 4-6 ключевых критериев "
                                    "(по строке на критерий, формат «критерий: А — … | Б — …»), затем 1-2 предложения вывода, "
                                    "что и кому лучше подходит. Без воды, обычный текст без markdown.", f"А: {a}\nБ: {b}")
                await event.edit(f"⚖️ {a} vs {b}\n\n{out}"[:3900], parse_mode=None)
            except Exception as exc:
                await edit("⚠️ Не вышло сравнить: " + html.escape(str(exc)[:200]))
            return True

        if cmd == "статус":
            try:
                await edit(await self._status_card(client, own_id))
            except Exception as exc:
                print(f"[Account AI status user={own_id}] {type(exc).__name__}: {exc}")
                await edit("⚠️ Не удалось собрать статус: " + html.escape(type(exc).__name__))
            return True

        if cmd == "флуд":
            await self._flood(event, client, args)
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
                async for msg in client.iter_messages(event.chat_id, limit=300):
                    if not msg.out or int(msg.id) == int(event.id):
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
                import io
                buf = io.BytesIO(image_bytes)
                buf.name = filename or "kumar.png"
                await event.edit(file=buf, text="🎨 Готово от Кумара", parse_mode=None)
            except Exception as exc:
                print(f"[Account AI image user={own_id}] {type(exc).__name__}: {exc}")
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

            async def on_own_command(event):
                try:
                    await self._run_account_command(event, client, own_id)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    print(f"[Account AI own command user={user_id}] {type(exc).__name__}: {exc}")

            client.add_event_handler(on_own_command, events.NewMessage(outgoing=True))
            self.clients[user_id] = client
            self.started_at[user_id] = time.time()
            rec["enabled"] = True
            rec["telegram_user_id"] = own_id
            rec.pop("history_enc", None)  # локальная история больше не нужна: .вспомнить ищет через Telegram
            rec.pop("_history_dirty", None)
            await self.app.save_memory_to_storage(force=True, reason="Запуск личного режима аккаунта")
            await self._notify_saved(user_id, "🔄 Личный режим Кумара восстановлен." if restored else "🟢 Личный режим Кумара запущен. Список команд: .помощь")
            return True, "Личный режим запущен. Автоответы отключены."
        except Exception as exc:
            print(f"[Account AI start user={user_id}] {type(exc).__name__}: {exc}")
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
