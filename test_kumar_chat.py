"""Group assistant regressions: real economy, mocked Telegram transport only."""

import asyncio
import json
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

from aiogram import Bot, Dispatcher
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import BanChatMember
from aiogram.types import ChatPermissions, Update
from test_kumar_gameplay import B
from kumar_chat import (
    ChatAssistant,
    ChatError,
    ChatRuntime,
    HELP,
    RANKS,
    parse,
    register,
)


def user(uid):
    return NS(
        id=uid,
        full_name=f"Игрок {uid}",
        first_name=f"Игрок {uid}",
        username=f"player{uid}",
        is_bot=False,
    )


def message(uid=1, text="", target=None, mid=1, cid=-100):
    bot = NS(
        id=999,
        get_chat_member=AsyncMock(return_value=NS(status="member", user=user(2))),
        get_chat=AsyncMock(
            return_value=NS(
                permissions=ChatPermissions(
                    can_send_messages=True, can_send_photos=False
                )
            )
        ),
        restrict_chat_member=AsyncMock(),
        ban_chat_member=AsyncMock(),
        unban_chat_member=AsyncMock(),
        send_message=AsyncMock(),
    )
    return NS(
        from_user=user(uid),
        chat=NS(id=cid, type="supergroup", title="Район"),
        reply_to_message=NS(from_user=user(target)) if target else None,
        text=text,
        caption=None,
        photo=None,
        sticker=None,
        sender_chat=None,
        migrate_to_chat_id=None,
        new_chat_members=None,
        left_chat_member=None,
        message_id=mid,
        bot=bot,
        reply=AsyncMock(),
        answer=AsyncMock(),
        delete=AsyncMock(),
    )


class ChatTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        B.LONG_TERM_MEMORY = {}
        self.now = 1805500000
        self.clock = patch.object(
            B,
            "now_local",
            side_effect=lambda: datetime.fromtimestamp(self.now, timezone.utc),
        )
        self.clock.start()
        self.saver = patch.object(B, "save_memory_to_storage", new_callable=AsyncMock)
        self.save = self.saver.start()
        self.chat = ChatAssistant(B, -100)
        self.runtime = ChatRuntime(B)
        for uid in range(1, 5):
            self.chat.see(user(uid))
        self.chat.data["ranks"]["1"] = 5

    def tearDown(self):
        self.clock.stop()
        self.saver.stop()

    async def execute(self, text, uid=1, target=None, msg=None):
        cmd, args = parse(text)
        return await self.chat.execute(msg or message(uid, text, target), cmd, args)

    def test_parser_longest_prefixes_aliases_and_reply_durations(self):
        cases = {
            " МУТ  30м @player2 ": ("мут", "30м @player2"),
            "варны очистить @player2": ("варны очистить", "@player2"),
            "брак да": ("брак да", ""),
            "погасить долг": ("погасить долг", ""),
            "кто актив": ("топ чата", ""),
            "кик молчунов подтвердить": ("кик молчунов", "подтвердить"),
            "/info": (None, ""),
            "кумар": (None, ""),
            "Привет, район": (None, ""),
        }
        for text, expected in cases.items():
            self.assertEqual(parse(text), expected)

    async def test_ranks_are_chat_local_and_never_game_admins(self):
        before = list(B.get_global_data()["admins"])
        await self.execute("+правая рука @player2")
        await self.execute("+бригадир @player3", uid=2)
        with self.assertRaises(ChatError):
            await self.execute("+правая рука @player4", uid=2)
        with self.assertRaises(ChatError):
            await self.execute("-ранг @player1", uid=2)
        self.assertEqual(ChatAssistant(B, -200).rank(2), 0)
        self.assertEqual(B.get_global_data()["admins"], before)
        self.assertFalse(B.is_admin(2))
        json.dumps(B.LONG_TERM_MEMORY)

    async def test_host_claim_creator_only_and_replaces_former_host(self):
        msg = message(2)
        with self.assertRaises(ChatError):
            await self.execute("хозяин района", uid=2, msg=msg)
        msg.bot.get_chat_member.return_value.status = "creator"
        await self.execute("хозяин района", uid=2, msg=msg)
        self.assertEqual(self.chat.rank(2), 5)
        self.assertEqual(self.chat.rank(1), 0)
        self.assertFalse(B.is_admin(2))

    async def test_inviter_receives_host_only_for_this_bot_first_addition(self):
        bot_user = NS(id=999, is_bot=True)
        msg = message(cid=-200)
        event = NS(
            chat=msg.chat,
            bot=msg.bot,
            from_user=user(3),
            old_chat_member=NS(status="left"),
            new_chat_member=NS(status="member", user=bot_user),
        )
        await self.runtime.membership(event)
        other = ChatAssistant(B, -200)
        self.assertEqual(other.rank(3), 5)
        self.assertEqual(self.chat.rank(3), 0)
        event.from_user = user(4)
        await self.runtime.membership(event)
        self.assertEqual(other.rank(4), 0)
        event.chat.id = -300
        event.new_chat_member.user = NS(id=888, is_bot=True)
        await self.runtime.membership(event)
        self.assertEqual(ChatAssistant(B, -300).rank(4), 0)
        self.assertFalse(B.is_admin(3))

    async def test_reply_and_absent_username_resolution(self):
        self.chat.data["members"]["2"]["present"] = False
        msg = message(target=2)
        self.assertEqual(self.chat.resolve(msg, "30м"), (2, "30м"))
        self.assertFalse(self.chat.data["members"]["2"]["present"])
        self.assertEqual(self.chat.resolve(message(), "@PLAYER2 100"), (2, "100"))
        with self.assertRaises(ChatError):
            self.chat.resolve(message(), "@unknown_name")

    async def test_denied_moderation_has_no_telegram_side_effects(self):
        msg = message(2, target=3)
        with self.assertRaises(ChatError):
            await self.execute("бан", uid=2, msg=msg)
        msg.bot.get_chat_member.assert_not_awaited()
        msg.bot.ban_chat_member.assert_not_awaited()
        self.assertFalse(self.chat.data["sanctions"])

    async def test_mute_unmute_default_permissions_and_admin_protection(self):
        msg = message(target=2)
        await self.execute("мут 30м", msg=msg)
        args = msg.bot.restrict_chat_member.call_args.kwargs
        self.assertEqual(args["until_date"], self.now + 1800)
        self.assertFalse(args["permissions"].can_send_messages)
        self.assertIn("мут:2", self.chat.data["sanctions"])
        await self.execute("размут", msg=msg)
        self.assertIs(
            msg.bot.restrict_chat_member.call_args.kwargs["permissions"],
            msg.bot.get_chat.return_value.permissions,
        )
        self.assertNotIn("мут:2", self.chat.data["sanctions"])
        msg.bot.get_chat_member.return_value.status = "administrator"
        with self.assertRaises(ChatError):
            await self.execute("бан", msg=msg)
        msg.bot.ban_chat_member.assert_not_awaited()

    async def test_api_failure_does_not_record_false_ban_and_partial_kick_is_visible(
        self,
    ):
        msg = message(target=2)
        err = TelegramBadRequest(
            method=BanChatMember(chat_id=-100, user_id=2), message="Forbidden"
        )
        msg.bot.ban_chat_member.side_effect = err
        with self.assertRaises(TelegramBadRequest):
            await self.execute("бан", msg=msg)
        self.assertFalse(self.chat.data["sanctions"])
        msg.bot.ban_chat_member.side_effect = None
        msg.bot.unban_chat_member.side_effect = err
        with self.assertRaises(TelegramBadRequest):
            await self.execute("кик", msg=msg)
        self.assertIn("бан:2", self.chat.data["sanctions"])
        self.assertFalse(self.chat.data["members"]["2"]["present"])
        msg.bot.unban_chat_member.side_effect = None
        await self.execute("разбан @player2", msg=msg)
        self.assertNotIn("бан:2", self.chat.data["sanctions"])

    async def test_public_rules_read_and_protected_edits(self):
        self.assertIn("Уважай", await self.execute("правила", uid=2))
        with self.assertRaises(ChatError):
            await self.execute("правила Свои правила", uid=2)
        await self.execute("правила Новые правила")
        self.assertEqual(await self.execute("правила", uid=2), "Новые правила")
        await self.execute("антиспам ВЫКЛ")
        self.assertFalse(self.chat.data["settings"]["antispam"])

    async def test_warn_history_and_custom_command_permissions(self):
        await self.execute("+смотрящий @player2")
        await self.execute("варн @player3 флуд", uid=2)
        await self.execute("снять варн @player3", uid=2)
        warnings = self.chat.data["warnings"]["3"]
        self.assertTrue(warnings[0]["removed"])
        self.assertIn("флуд", await self.execute("варны @player3"))
        self.assertIn("варн", await self.execute("журнал"))
        await self.execute("права команды мут 3")
        await self.execute("+бригадир @player2")
        with self.assertRaises(ChatError):
            await self.execute("мут @player3", uid=2)
        await self.execute("права команды монетка 3")
        with self.assertRaises(ChatError):
            await self.execute("монетка", uid=3)

    async def test_shared_transfer_insufficient_balance_self_and_negative(self):
        before = [B.get_user_economy(i)["balance"] for i in (1, 2)]
        await self.execute("дай @player2 100")
        self.assertEqual(
            [B.get_user_economy(i)["balance"] for i in (1, 2)],
            [before[0] - 100, before[1] + 100],
        )
        for command in (
            "дай @player2 -1",
            "дай @player2 100000000",
            "дай @player1 100",
        ):
            with self.assertRaises(ChatError):
                await self.execute(command)
        self.assertEqual(
            sum(B.get_user_economy(i)["balance"] for i in (1, 2)), sum(before)
        )

    async def test_debt_requires_consent_and_pays_exactly_once(self):
        before = B.get_user_economy(2)["balance"]
        await self.execute("долг @player2 500")
        self.assertFalse(self.chat.data["debts"])
        with self.assertRaises(ChatError):
            await self.execute("долг да", uid=3)
        await self.execute("долг да", uid=2)
        self.assertEqual(B.get_user_economy(2)["balance"], before)
        await self.execute("погасить долг", uid=2)
        self.assertEqual(B.get_user_economy(2)["balance"], before - 500)
        with self.assertRaises(ChatError):
            await self.execute("погасить долг", uid=2)

    async def test_relationship_consent_expiry_and_divorce(self):
        await self.execute("брак @player2")
        self.assertFalse(self.chat.data["pairs"])
        await self.execute("брак да", uid=2)
        self.assertEqual(self.chat.data["pairs"]["1"], self.chat.data["pairs"]["2"])
        with self.assertRaises(ChatError):
            await self.execute("отношения @player1", uid=3)
        await self.execute("развод", uid=2)
        self.assertFalse(self.chat.data["pairs"])
        self.now += 70
        await self.execute("отношения @player3")
        self.now += 86401
        with self.assertRaises(ChatError):
            await self.execute("отношения да", uid=3)

    async def test_job_shared_across_chats_cooldown_and_double_claim(self):
        await self.execute("работа")
        other = ChatAssistant(B, -200)
        other.see(user(1))
        with self.assertRaises(ChatError):
            await other.execute(message(cid=-200), "работа", "")
        with self.assertRaises(ChatError):
            await self.execute("зарплата")
        before = B.get_user_economy(1)["balance"]
        self.now += 1200
        await other.execute(message(cid=-200), "зарплата", "")
        self.assertEqual(B.get_user_economy(1)["balance"], before + 200)
        with self.assertRaises(ChatError):
            await self.execute("зарплата")
        with self.assertRaises(ChatError):
            await self.execute("работа")

    async def test_activity_dedup_utc_days_month_and_observation_scope(self):
        self.chat.count(message(mid=1))
        self.chat.count(message(mid=1))
        self.assertEqual(self.chat.stats(1), 1)
        self.now += 86400
        self.chat.count(message(mid=2))
        self.assertEqual(self.chat.stats(1, 1), 1)
        self.assertEqual(self.chat.stats(1, 7), 2)
        self.now += 30 * 86400
        self.chat.count(message(mid=3))
        self.assertEqual(self.chat.stats(1, 30), 1)
        self.assertIn("Игрок 1 — 1", await self.execute("стата месяца"))
        other = ChatAssistant(B, -200)
        self.assertFalse(other.active())

    async def test_silent_kick_preview_confirmation_and_admin_exclusion(self):
        self.now += 31 * 86400
        msg = message()
        msg.bot.get_chat_member.side_effect = lambda cid, uid: NS(
            status="administrator" if uid == 2 else "member", user=user(uid)
        )
        with self.assertRaises(ChatError):
            await self.execute("кик молчунов подтвердить", msg=msg)
        await self.execute("кик молчунов", msg=msg)
        out = await self.execute("кик молчунов подтвердить", msg=msg)
        self.assertIn("Игрок 3", out)
        self.assertNotIn("Игрок 2", out)
        self.assertEqual(msg.bot.ban_chat_member.await_count, 2)

    async def test_birthday_profile_and_dossier_paging(self):
        with self.assertRaises(ChatError):
            await self.execute("день рождения 31.02")
        await self.execute("день рождения 29.02")
        self.assertIn("29.02", await self.execute("день рождения @player1", uid=2))
        B.get_user_economy(2)["ledger"] = [
            dict(ts=self.now, reason=f"Операция{i}", money=1, authority=0)
            for i in range(21)
        ]
        out = await self.execute("досье @player2 3")
        self.assertIn("страница 3/3", out)
        self.assertIn("Операция0:", out)
        self.assertNotIn("Операция20:", out)
        self.assertIn("Замутов:", await self.execute("мой профиль"))

    async def test_all_help_categories_and_play_commands(self):
        for category in HELP:
            text = self.chat.help(category)
            self.assertIn(category, text)
            self.assertLess(len(text), 4096)
        for command in (
            "обнять @player2",
            "дать пять @player2",
            "пожать руку @player2",
            "угостить кебабом @player2",
            "подкатить к @player2",
            "похвалить @player2",
            "оскорбить @player2",
            "поцеловать @player2",
            "пнуть @player2",
            "кинуть тапком @player2",
            "шипперим",
            "совместимость @player2",
            "кто сегодня легенда",
            "кто лох",
            "пинг",
            "данет пойдём?",
            "шанс победить",
            "монетка",
            "рулетка",
            "скажи <b>текст</b>",
            "предсказание",
            "достижения",
            "топ богатых",
            "топ авторитетов",
            "актив чата",
            "новички",
            "браки",
            "банлист",
            "мутлист",
            "мой айди",
            "кошелёк",
        ):
            self.assertIsInstance(await self.execute(command), str, command)

    async def test_duel_reuses_existing_persistent_battle_and_callbacks(self):
        msg = message(target=2)
        await self.execute("вызвать на дуэль", msg=msg)
        duel = next(iter(B.ACTIVE_DUELS.values()))
        self.assertEqual(
            (duel["challenger_id"], duel["target_id"], duel["bet"], duel["chat_id"]),
            (1, 2, 100, -100),
        )
        callback = (
            msg.reply.call_args.kwargs["reply_markup"]
            .inline_keyboard[0][0]
            .callback_data
        )
        self.assertTrue(callback.startswith("duel:accept:"))

    async def test_middleware_passes_old_commands_and_private_messages(self):
        handler = AsyncMock(return_value="old handler")
        for i, text in enumerate(("/info", "кумар расскажи историю", "привет"), 10):
            self.assertEqual(
                await self.runtime(handler, message(2, text, mid=i), {}), "old handler"
            )
        private = message(2, "мут @player3")
        private.chat.type = "private"
        self.assertEqual(await self.runtime(handler, private, {}), "old handler")
        msg = message(2, "мой айди", mid=20)
        before = handler.await_count
        await self.runtime(handler, msg, {})
        self.assertEqual(handler.await_count, before)
        msg.answer.assert_awaited_once()
        self.assertEqual(msg.answer.call_args.kwargs["parse_mode"], None)
        self.assertIn("2", msg.answer.call_args.args[0])
        await self.runtime(handler, msg, {})
        self.assertEqual(msg.answer.await_count, 1)

    async def test_flood_blocks_duplicate_and_fast_messages_with_warning_history(self):
        handler = AsyncMock()
        for i in range(3):
            msg = message(2, "одинаковый текст", mid=50 + i)
            await self.runtime(handler, msg, {})
        self.assertEqual(handler.await_count, 2)
        msg.delete.assert_awaited_once()
        self.assertEqual(len(self.chat.data["warnings"]["2"]), 1)
        self.assertEqual(self.chat.stats(2), 2)
        self.now += 70
        handler.reset_mock()
        for i in range(8):
            msg = message(3, f"разный текст {i}", mid=80 + i)
            await self.runtime(handler, msg, {})
        self.assertEqual(handler.await_count, 7)
        self.assertEqual(len(self.chat.data["warnings"]["3"]), 1)

    async def test_flood_admin_exemption_and_config_disable(self):
        msg = message(2, "текст")
        msg.bot.get_chat_member.return_value.status = "administrator"
        for _ in range(10):
            self.assertFalse(await self.runtime.spam(self.chat, msg))
        msg.delete.assert_not_awaited()
        self.assertFalse(self.chat.data["warnings"])
        self.chat.data["settings"]["antispam"] = False
        self.assertFalse(await self.runtime.spam(self.chat, message(3, "текст")))

    async def test_welcome_events_dedup_leaving_and_promotions(self):
        msg = message()
        newcomer = user(10)
        await self.runtime.welcome(self.chat, msg.bot, newcomer)
        await self.runtime.welcome(self.chat, msg.bot, newcomer)
        self.assertEqual(msg.bot.send_message.await_count, 1)
        self.assertIn("Правила:", msg.bot.send_message.call_args.args[1])
        self.assertIn("Игрок 10", await self.execute("новички"))
        event = NS(
            chat=msg.chat,
            bot=msg.bot,
            from_user=user(1),
            old_chat_member=NS(status="member"),
            new_chat_member=NS(status="administrator", user=newcomer),
        )
        self.now += 100
        await self.runtime.membership(event)
        self.assertEqual(msg.bot.send_message.await_count, 1)
        event.new_chat_member.status = "left"
        await self.runtime.membership(event)
        self.assertFalse(self.chat.data["members"]["10"]["present"])

    async def test_event_cooldown_opt_in_and_json_reload(self):
        self.chat.data["settings"]["events"] = True
        handler = AsyncMock()
        with patch("kumar_chat.random.random", return_value=0):
            first = message(2, "разговор", mid=500)
            await self.runtime(handler, first, {})
            second = message(2, "продолжение", mid=501)
            await self.runtime(handler, second, {})
        first.answer.assert_awaited_once()
        second.answer.assert_not_awaited()
        B.LONG_TERM_MEMORY = json.loads(json.dumps(B.LONG_TERM_MEMORY))
        self.assertEqual(ChatAssistant(B, -100).stats(2), 2)
        self.assertEqual(ChatAssistant(B, -100).rank(1), 5)

    async def test_permission_alias_and_long_gather_mentions(self):
        await self.execute("права команды богачи чата 3")
        with self.assertRaises(ChatError):
            await self.execute("богачи чата", uid=2)
        for uid in range(5, 35):
            person = user(uid)
            person.full_name = "<&>" * 40
            self.chat.see(person)
        msg = message()
        await self.execute("общий сбор Текст встречи", msg=msg)
        payload = msg.answer.call_args.args[0]
        self.assertEqual(payload.count("tg://user?id="), 30)
        self.assertIn("&lt;", payload)
        self.assertEqual(msg.answer.call_args.kwargs["parse_mode"], "HTML")
        with self.assertRaises(ChatError):
            await self.execute("общий сбор Повтор", msg=msg)

    async def test_callback_menu_and_background_flush_shutdown(self):
        msg = message()
        query = NS(message=msg, data="chathelp:0", answer=AsyncMock())
        await self.runtime.callback(query)
        self.assertIn("Профили", msg.answer.call_args.args[0])
        query.data = "chathelp:999"
        await self.runtime.callback(query)
        self.assertEqual(msg.answer.await_count, 1)
        self.runtime.dirty = True
        await self.runtime.start()
        await self.runtime.close()
        self.assertTrue(self.runtime.task.done())
        self.save.assert_awaited_once()

    async def test_dirty_during_save_is_not_lost(self):
        self.runtime.dirty = True

        async def mutate(**kwargs):
            self.runtime.dirty = True

        self.save.side_effect = mutate
        await self.runtime.save()
        self.assertTrue(self.runtime.dirty)

    async def test_real_aiogram_dispatch_help_and_legacy_fallthrough(self):
        dp = Dispatcher()
        runtime = register(dp, B)
        legacy = AsyncMock(return_value="legacy")

        async def legacy_handler(message):
            return await legacy(message)

        dp.message.register(legacy_handler)
        bot = Bot("123456:test-transport")
        bot.session.make_request = AsyncMock(return_value=True)

        def update(mid, text, kind="supergroup"):
            return Update.model_validate(
                {
                    "update_id": mid,
                    "message": {
                        "message_id": mid,
                        "date": self.now,
                        "chat": {"id": -100, "type": kind, "title": "Район"},
                        "from": {
                            "id": 2,
                            "is_bot": False,
                            "first_name": "Two",
                            "username": "player2",
                        },
                        "text": text,
                    },
                }
            )

        try:
            await dp.feed_update(bot, update(901, "помощь"))
            legacy.assert_not_awaited()
            request = bot.session.make_request.call_args.args[1]
            self.assertEqual(len(request.reply_markup.inline_keyboard), len(HELP))
            await dp.feed_update(bot, update(902, "/info"))
            legacy.assert_awaited_once()
            self.assertIn("chat_member", dp.resolve_used_update_types())
            self.assertIn("my_chat_member", dp.resolve_used_update_types())
        finally:
            await bot.session.close()
