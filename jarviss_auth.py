"""Invite-only, per-user authentication for Jarviss.

Tokens are high-entropy secrets shown once to the invited Telegram user.
Only SHA-256 hashes are persisted. Requires PostgreSQL (DATABASE_URL); fails closed.
"""
from __future__ import annotations

import hashlib
import os
import secrets

import asyncpg

import jarviss_accounts
from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command, CommandObject

POOL: asyncpg.Pool | None = None


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _new_token() -> str:
    return "jv1_" + secrets.token_urlsafe(32)


def _new_invite() -> str:
    return "jvi_" + secrets.token_urlsafe(24)


async def init(database_url: str) -> None:
    global POOL
    if not database_url:
        raise RuntimeError("Jarviss auth requires DATABASE_URL; refusing shared-token fallback")
    if POOL is None:
        POOL = await asyncpg.create_pool(database_url, min_size=1, max_size=5, command_timeout=15)
    async with POOL.acquire() as conn:
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS jarviss_invites (
                id BIGSERIAL PRIMARY KEY,
                telegram_id BIGINT NOT NULL,
                invite_hash TEXT NOT NULL UNIQUE,
                created_by BIGINT NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                expires_at TIMESTAMPTZ NOT NULL,
                used_at TIMESTAMPTZ
            )
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS jarviss_tokens (
                id BIGSERIAL PRIMARY KEY,
                telegram_id BIGINT NOT NULL,
                token_hash TEXT NOT NULL UNIQUE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                last_used_at TIMESTAMPTZ,
                revoked_at TIMESTAMPTZ
            )
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS jarviss_tokens_user_active_idx
            ON jarviss_tokens (telegram_id) WHERE revoked_at IS NULL
        """)
    # Аккаунты по логину и паролю. Сбой здесь не должен отключать старые токены из Telegram-приглашений.
    try:
        secret = os.environ.get("JARVISS_AUTH_SECRET", "").strip() or os.environ.get("BOT_TOKEN", "").strip()
        await jarviss_accounts.init(POOL, secret)
        print("[Jarviss auth] login/password accounts ready", flush=True)
    except Exception as exc:
        print(f"[Jarviss auth] login/password accounts DISABLED: {type(exc).__name__}: {exc}", flush=True)
    # Отдельные веб-учётки связаны с реальными Telegram ID и не используют отрицательные ID Jarviss.
    try:
        import kumar_web_messenger
        await kumar_web_messenger.init(POOL)
        print("[Kumar Web Messenger] PostgreSQL auth ready", flush=True)
    except Exception as exc:
        print(f"[Kumar Web Messenger] auth DISABLED: {type(exc).__name__}", flush=True)


def register(dp: Dispatcher, bot: Bot, is_owner) -> None:
    import kumar_web_messenger
    kumar_web_messenger.register_bot(dp)

    @dp.message(Command("jarviss_me"))
    async def my_jarviss_id(message: types.Message):
        user = message.from_user
        if not user or message.chat.type != "private":
            return
        await message.answer(
            f"Твой Telegram ID: <code>{user.id}</code>\\n"
            "Отправь этот ID администратору, если хочешь получить приглашение Jarviss.",
            parse_mode="HTML",
        )

    @dp.message(Command("jarviss_invite"))
    async def invite_user(message: types.Message, command: CommandObject):
        user = message.from_user
        if not user or message.chat.type != "private" or not is_owner(user.id):
            return
        if POOL is None:
            await message.answer("Авторизация Jarviss не настроена: нет PostgreSQL.")
            return
        raw = (command.args or "").strip()
        try:
            target_id = int(raw)
            if target_id <= 0:
                raise ValueError
        except ValueError:
            await message.answer("Использование: /jarviss_invite TELEGRAM_ID")
            return
        code = _new_invite()
        async with POOL.acquire() as conn:
            await conn.execute(
                "INSERT INTO jarviss_invites (telegram_id, invite_hash, created_by, expires_at) "
                "VALUES ($1, $2, $3, now() + interval '24 hours')",
                target_id, _digest(code), user.id,
            )
        try:
            await bot.send_message(
                target_id,
                "💎 Тебя пригласили пользоваться Jarviss.\n"
                "Активируй приглашение командой:\n"
                f"/jarviss_activate {code}\n\n"
                "Код действует 24 часа и привязан к твоему Telegram ID."
            )
            await message.answer(f"Приглашение отправлено пользователю {target_id}. Срок: 24 часа.")
        except Exception:
            await message.answer(
                f"Пользователь {target_id} ещё не открыл диалог с ботом. "
                "Пусть сначала отправит /start, затем повтори команду. "
                "Код не показывается в группах и не создаётся повторно автоматически."
            )
            async with POOL.acquire() as conn:
                await conn.execute(
                    "DELETE FROM jarviss_invites WHERE invite_hash = $1 AND used_at IS NULL",
                    _digest(code),
                )

    @dp.message(Command("jarviss_activate"))
    async def activate(message: types.Message, command: CommandObject):
        user = message.from_user
        if not user or message.chat.type != "private":
            return
        if POOL is None:
            await message.answer("Авторизация Jarviss временно недоступна.")
            return
        code = (command.args or "").strip()
        if not code.startswith("jvi_") or len(code) > 100:
            await message.answer("Неверный код приглашения. Запроси новое приглашение у администратора.")
            return
        token = _new_token()
        async with POOL.acquire() as conn:
            async with conn.transaction():
                invite = await conn.fetchrow(
                    "SELECT id, telegram_id FROM jarviss_invites "
                    "WHERE invite_hash=$1 AND used_at IS NULL AND expires_at > now() FOR UPDATE",
                    _digest(code),
                )
                if not invite or int(invite["telegram_id"]) != user.id:
                    invite = None
                if invite:
                    await conn.execute(
                        "UPDATE jarviss_invites SET used_at=now() WHERE id=$1", invite["id"]
                    )
                    await conn.execute(
                        "INSERT INTO jarviss_tokens (telegram_id, token_hash) VALUES ($1, $2)",
                        user.id, _digest(token),
                    )
                    # Send before revoking any existing token. If Telegram delivery fails,
                    # the transaction rolls back and the invite remains usable.
                    await message.answer(
                        "✅ Jarviss активирован! Это твой личный токен. Он показывается один раз.\n\n"
                        f"<code>{token}</code>\n\n"
                        "Скопируй его в приложении Jarviss. Не пересылай и не публикуй токен.",
                        parse_mode="HTML",
                    )
                    await conn.execute(
                        "UPDATE jarviss_tokens SET revoked_at=now() "
                        "WHERE telegram_id=$1 AND token_hash <> $2 AND revoked_at IS NULL",
                        user.id, _digest(token),
                    )
        if not invite:
            await message.answer("Приглашение недействительно, истекло или выдано другому Telegram-аккаунту.")
            return

    @dp.message(Command("jarviss_users"))
    async def list_users(message: types.Message):
        user = message.from_user
        if not user or message.chat.type != "private" or not is_owner(user.id):
            return
        if POOL is None:
            await message.answer("Авторизация Jarviss не настроена.")
            return
        async with POOL.acquire() as conn:
            rows = await conn.fetch("""
                SELECT telegram_id, max(created_at) AS issued_at,
                       bool_or(revoked_at IS NULL) AS active,
                       max(last_used_at) AS last_used
                FROM jarviss_tokens GROUP BY telegram_id ORDER BY max(created_at) DESC LIMIT 100
            """)
        if not rows:
            await message.answer("Пользователей Jarviss пока нет.")
            return
        lines = ["<b>Jarviss users</b>"]
        for row in rows:
            status = "активен" if row["active"] else "отозван"
            lines.append(f"• <code>{row['telegram_id']}</code> — {status}")
        await message.answer("\n".join(lines), parse_mode="HTML")

    @dp.message(Command("jarviss_revoke"))
    async def revoke_user(message: types.Message, command: CommandObject):
        user = message.from_user
        if not user or message.chat.type != "private" or not is_owner(user.id):
            return
        if POOL is None:
            await message.answer("Авторизация Jarviss не настроена.")
            return
        try:
            target_id = int((command.args or "").strip())
        except ValueError:
            await message.answer("Использование: /jarviss_revoke TELEGRAM_ID")
            return
        async with POOL.acquire() as conn:
            result = await conn.execute(
                "UPDATE jarviss_tokens SET revoked_at=now() "
                "WHERE telegram_id=$1 AND revoked_at IS NULL", target_id,
            )
        count = int(result.rsplit(" ", 1)[-1])
        await message.answer(f"Отозвано активных токенов: {count}. Пользователь: {target_id}.")

    @dp.message(Command("jarviss_reset"))
    async def reset_user(message: types.Message, command: CommandObject):
        user = message.from_user
        if not user or message.chat.type != "private" or not is_owner(user.id):
            return
        if POOL is None:
            await message.answer("Авторизация Jarviss не настроена.")
            return
        try:
            target_id = int((command.args or "").strip())
        except ValueError:
            await message.answer("Использование: /jarviss_reset TELEGRAM_ID")
            return
        token = _new_token()
        async with POOL.acquire() as conn:
            async with conn.transaction():
                exists = await conn.fetchval(
                    "SELECT EXISTS(SELECT 1 FROM jarviss_tokens WHERE telegram_id=$1)", target_id
                )
                if exists:
                    await conn.execute(
                        "INSERT INTO jarviss_tokens (telegram_id, token_hash) VALUES ($1, $2)",
                        target_id, _digest(token),
                    )
                    # Deliver the replacement before revoking the old token.
                    # A Telegram delivery error rolls back this transaction.
                    await bot.send_message(
                        target_id,
                        "🔐 Твой новый токен Jarviss. Старый токен будет отключён после доставки.\\n"
                        f"<code>{token}</code>\\nСкопируй новый токен в приложение.",
                        parse_mode="HTML",
                    )
                    await conn.execute(
                        "UPDATE jarviss_tokens SET revoked_at=now() "
                        "WHERE telegram_id=$1 AND token_hash <> $2 AND revoked_at IS NULL",
                        target_id, _digest(token),
                    )
        if not exists:
            await message.answer("Пользователь не найден. Сначала выдай ему приглашение.")
            return
        await message.answer(f"Новый токен отправлен пользователю {target_id}.")


async def authenticate_request(request):
    """Return the authenticated user id or None. No legacy shared-token fallback.

    Positive id = Telegram user (invite token jv1_); negative id = login/password account (token jva_).
    """
    if POOL is None:
        return None
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        return None
    token = auth[7:].strip()
    if token.startswith(jarviss_accounts.ACCESS_PREFIX):
        # Аккаунт по логину и паролю: id отрицательный, чтобы не совпасть с Telegram ID.
        account_id = jarviss_accounts.verify_access(token)
        return -account_id if account_id else None
    if not token.startswith("jv1_") or len(token) > 100:
        return None
    async with POOL.acquire() as conn:
        row = await conn.fetchrow(
            "UPDATE jarviss_tokens SET last_used_at=now() "
            "WHERE token_hash=$1 AND revoked_at IS NULL RETURNING telegram_id",
            _digest(token),
        )
    return int(row["telegram_id"]) if row else None
