"""Привязка аккаунта приложения (логин/пароль) к Telegram-аккаунту Kumar для кошелька и магазина.

Поток:
  1. Приложение: POST /jarviss/market {action:"link_start"} -> одноразовый код (10 минут).
  2. Пользователь в Telegram отправляет боту: /klogin КОД.
  3. Бот показывает, какой аккаунт приложения просит доступ, и просит подтвердить кнопкой.
  4. После подтверждения аккаунт приложения получает доступ к кошельку этого Telegram-пользователя.

Код одноразовый, хранится только как SHA-256, привязывается к конкретному аккаунту приложения.
Подтвердить может только тот же Telegram-пользователь, который отправил /klogin.
"""
from __future__ import annotations

import hashlib
import secrets
import time

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # без 0/O/1/I
CODE_LEN = 8
TTL = 600
MAX_ATTEMPTS = 6        # неверных попыток на Telegram-пользователя за окно
ATTEMPT_WINDOW = 300


class LinkError(Exception):
    pass


def _norm(code: str) -> str:
    return "".join(ch for ch in str(code or "").upper() if ch.isalnum())


def _digest(code: str) -> str:
    return hashlib.sha256(_norm(code).encode()).hexdigest()


def format_code(raw: str) -> str:
    return f"{raw[:4]}-{raw[4:]}"


class Linker:
    def __init__(self, B):
        self.B = B

    def _st(self) -> dict:
        m = self.B.get_global_data().setdefault("market", {})
        m.setdefault("links", {})       # str(account_uid) -> telegram_id
        m.setdefault("link_codes", {})  # digest -> {account, username, exp, claimed_by}
        m.setdefault("link_fail", {})   # str(tg_id) -> [timestamps]
        return m

    def _purge(self, now: float) -> None:
        codes = self._st()["link_codes"]
        for k in [k for k, v in codes.items() if v["exp"] <= now]:
            codes.pop(k, None)

    def linked_uid(self, uid: int) -> int | None:
        """Telegram-ID, чей кошелёк доступен этому аккаунту, или None."""
        uid = int(uid)
        if uid > 0:
            return uid
        tg = self._st()["links"].get(str(uid))
        return int(tg) if tg else None

    def start(self, account_uid: int, username: str, now: float | None = None) -> dict:
        now = time.time() if now is None else now
        if int(account_uid) > 0:
            raise LinkError("Этот аккаунт уже вошёл через Telegram.")
        st = self._st()
        self._purge(now)
        for k in [k for k, v in st["link_codes"].items() if v["account"] == int(account_uid)]:
            st["link_codes"].pop(k, None)  # один активный код на аккаунт
        raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LEN))
        st["link_codes"][_digest(raw)] = {"account": int(account_uid), "username": str(username or "")[:32],
                                          "exp": now + TTL, "claimed_by": None}
        return {"code": format_code(raw), "expires_in": TTL, "command": f"/klogin {format_code(raw)}"}

    def _failed(self, tg_id: int, now: float) -> None:
        hits = [t for t in self._st()["link_fail"].get(str(tg_id), []) if now - t < ATTEMPT_WINDOW]
        hits.append(now)
        self._st()["link_fail"][str(tg_id)] = hits

    def claim(self, tg_id: int, code: str, now: float | None = None) -> tuple[str, str]:
        """Telegram-пользователь ввёл код. Возвращает (ключ для подтверждения, имя аккаунта приложения)."""
        now = time.time() if now is None else now
        st = self._st()
        self._purge(now)
        recent = [t for t in st["link_fail"].get(str(tg_id), []) if now - t < ATTEMPT_WINDOW]
        if len(recent) >= MAX_ATTEMPTS:
            raise LinkError("Слишком много неверных попыток. Подожди несколько минут.")
        key = _digest(code)
        entry = st["link_codes"].get(key)
        if not entry or len(_norm(code)) != CODE_LEN:
            self._failed(tg_id, now)
            raise LinkError("Код неверный или истёк. Получи новый в приложении (Market).")
        entry["claimed_by"] = int(tg_id)
        return key[:16], entry["username"] or f"аккаунт #{-entry['account']}"

    def confirm(self, tg_id: int, key: str, now: float | None = None) -> str:
        now = time.time() if now is None else now
        st = self._st()
        self._purge(now)
        for digest, entry in st["link_codes"].items():
            if digest[:16] == key and entry["claimed_by"] == int(tg_id):
                st["links"][str(entry["account"])] = int(tg_id)
                st["link_codes"].pop(digest, None)
                return entry["username"] or f"аккаунт #{-entry['account']}"
        raise LinkError("Запрос устарел или принадлежит другому пользователю.")

    def reject(self, tg_id: int, key: str) -> None:
        codes = self._st()["link_codes"]
        for digest, entry in list(codes.items()):
            if digest[:16] == key and entry["claimed_by"] == int(tg_id):
                codes.pop(digest, None)

    def unlink(self, account_uid: int) -> None:
        self._st()["links"].pop(str(int(account_uid)), None)


def register_bot(dp, B_module) -> None:
    """Команда /klogin КОД и кнопки подтверждения. B_module — модуль bot.py (используется лениво)."""
    from aiogram import F, types
    from aiogram.filters import Command, CommandObject
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

    @dp.message(Command("klogin"))
    async def klogin(message: types.Message, command: CommandObject):
        user = message.from_user
        if not user or message.chat.type != "private":
            return
        code = (command.args or "").strip()
        if not code:
            await message.answer("Открой в приложении Kumar вкладку Market, получи код и отправь:\n/klogin КОД")
            return
        try:
            key, name = Linker(B_module).claim(user.id, code)
        except LinkError as e:
            await message.answer(f"⚠️ {e}")
            return
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="✅ Подтвердить", callback_data=f"klink:y:{key}"),
            InlineKeyboardButton(text="❌ Это не я", callback_data=f"klink:n:{key}"),
        ]])
        await message.answer(
            f"🔐 Аккаунт приложения «{name}» просит доступ к твоему кошельку Napas и покупкам Kumar Market.\n"
            "Подтверждай, только если это ты сам вошёл в приложение.", reply_markup=kb)

    @dp.callback_query(F.data.startswith("klink:"))
    async def klink_cb(callback: types.CallbackQuery):
        try:
            _, action, key = callback.data.split(":", 2)
        except ValueError:
            await callback.answer()
            return
        linker = Linker(B_module)
        if action == "n":
            linker.reject(callback.from_user.id, key)
            await callback.message.edit_text("Запрос отклонён.")
            await callback.answer()
            return
        try:
            name = linker.confirm(callback.from_user.id, key)
        except LinkError as e:
            await callback.message.edit_text(f"⚠️ {e}")
            await callback.answer()
            return
        try:
            await B_module.save_memory_to_storage(force=True, reason="market_link")
        except Exception as exc:
            print(f"[Kumar Market] link save failed: {type(exc).__name__}")
        await callback.message.edit_text(f"✅ Аккаунт «{name}» подключён. Открой Market в приложении.")
        await callback.answer()
