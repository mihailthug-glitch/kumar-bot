"""Сквозная проверка: .автоответчик внутри настоящего kumar_account_ai.AccountAIManager.

aiogram, aiohttp и Telethon подменяются заглушками на время теста (сеть и реальный Telegram не нужны),
а вот сам менеджер, ask_llm и автоответчик — настоящие.
"""
import asyncio
import importlib
import os
import sys
import types
import unittest
from unittest import mock

from cryptography.fernet import Fernet


class _Any:
    """Принимает любые цепочки атрибутов и вызовы (нужен вместо aiogram.F)."""
    def __getattr__(self, name):
        return self

    def __call__(self, *args, **kwargs):
        return self


def _module(name, **attrs):
    mod = types.ModuleType(name)
    mod.__dict__.update(attrs)
    return mod


class FakeTG:
    instances = []

    def __init__(self, session, api_id, api_hash):
        self.handlers = []
        self.sent = []
        self.connected = False
        FakeTG.instances.append(self)

    async def connect(self):
        self.connected = True

    async def disconnect(self):
        self.connected = False

    async def is_user_authorized(self):
        return True

    async def get_me(self):
        return types.SimpleNamespace(id=7, first_name="Я", last_name=None, username="me")

    def add_event_handler(self, callback, event):
        self.handlers.append((callback, event))

    async def send_message(self, chat_id, text, **kwargs):
        self.sent.append((chat_id, text, kwargs))

    async def get_messages(self, chat_id, limit=None):
        return []


class NewMessage:
    def __init__(self, **kwargs):
        self.kwargs = kwargs


class FakeApp:
    BASE_SYSTEM_PROMPT = "Ты — Кумар Напасович (тестовый характер)."

    def __init__(self):
        self.glob = {}
        self.saves = []
        self.llm_calls = []

    def get_global_data(self):
        return self.glob

    async def save_memory_to_storage(self, force=False, reason=None):
        self.saves.append(reason)

    async def generate_kumar_reply(self, prompt, system_override=None, request_text=None, **kw):
        self.llm_calls.append({"prompt": prompt, "system": system_override})
        return "Да всё чётко, брат"


class FakeDP:
    class _Reg:
        def register(self, *args, **kwargs):
            return None

    def __init__(self):
        self.message = self._Reg()
        self.callback_query = self._Reg()


class Sender:
    first_name = "Аня"
    last_name = None
    bot = False


class CmdEvent:
    def __init__(self, text, chat_id=-100, mid=10):
        self.raw_text = text
        self.chat_id = chat_id
        self.id = mid
        self.out = True
        self.is_channel = True
        self.is_group = True
        self.edits = []

    async def edit(self, text=None, **kwargs):
        self.edits.append((text, kwargs))

    async def get_reply_message(self):
        return None

    async def get_chat(self):
        return types.SimpleNamespace(title="Тестовая группа")


class InEvent:
    def __init__(self, text, chat_id=-100, mid=77):
        self.raw_text = text
        self.chat_id = chat_id
        self.out = False
        self.is_channel = True
        self.is_group = True
        self.message = types.SimpleNamespace(id=mid, message=text, raw_text=text, entities=[], action=None,
                                             via_bot_id=None, out=False, sender=None)

    async def get_sender(self):
        return Sender()


class AutoreplyWiringTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        FakeTG.instances.clear()
        stubs = {
            "aiogram": _module("aiogram", F=_Any(), types=_module("aiogram.types")),
            "aiogram.filters": _module("aiogram.filters", Command=_Any()),
            "aiogram.types": _module("aiogram.types", InlineKeyboardButton=_Any(), InlineKeyboardMarkup=_Any()),
            "aiohttp": _module("aiohttp"),
            "telethon": _module("telethon", TelegramClient=FakeTG, events=_module("telethon.events",
                                                                                  NewMessage=NewMessage)),
            "telethon.sessions": _module("telethon.sessions", StringSession=lambda s: s),
        }
        patcher = mock.patch.dict(sys.modules, stubs)
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("kumar_account_ai", "kumar_account_tools"):
            sys.modules.pop(name, None)
        env = mock.patch.dict(os.environ, {"USER_SESSION_ENCRYPTION_KEY": Fernet.generate_key().decode()})
        env.start()
        self.addCleanup(env.stop)

        self.AAI = importlib.import_module("kumar_account_ai")
        self.app = FakeApp()
        self.mgr = self.AAI.AccountAIManager(FakeDP(), self.app)
        seal = self.mgr._seal
        self.mgr._records()["7"] = {"api_id_enc": seal("1"), "api_hash_enc": seal("h"),
                                    "session_enc": seal("s"), "enabled": False}
        self.addAsyncCleanup(self.mgr.shutdown)

    async def test_command_list_stays_in_sync_between_bot_and_mini_app(self):
        import kumar_os_personal
        self.assertIn("автоответчик", self.AAI.KNOWN_COMMANDS)
        self.assertEqual(set(self.AAI.KNOWN_COMMANDS), set(kumar_os_personal.BUILTIN))

    async def test_starting_the_account_registers_command_and_incoming_handlers(self):
        ok, detail = await self.mgr._start_account(7)
        self.assertTrue(ok, detail)
        client = FakeTG.instances[0]
        kinds = sorted(tuple(sorted(ev.kwargs.items())) for _, ev in client.handlers)
        self.assertEqual(kinds, [(("incoming", True),), (("outgoing", True),)])
        self.assertIn(".автоответчик", detail)

    async def test_full_flow_command_then_reply_with_kumar_engine_and_bot_link(self):
        ok, detail = await self.mgr._start_account(7)
        self.assertTrue(ok, detail)
        client = FakeTG.instances[0]
        on_command = next(cb for cb, ev in client.handlers if ev.kwargs.get("outgoing"))
        on_incoming = next(cb for cb, ev in client.handlers if ev.kwargs.get("incoming"))

        cmd = CmdEvent(".автоответчик")
        await on_command(cmd)
        self.assertIn("Автоответчик Кумара включён", cmd.edits[-1][0])
        self.assertEqual(cmd.edits[-1][1].get("parse_mode"), "html")
        self.assertTrue(self.mgr._records()["7"]["autoresponder"]["-100"]["active"])
        self.assertIn("Автоответчик включён", self.app.saves)

        client.sent.clear()
        await on_incoming(InEvent("как сам, бро?", mid=77))
        self.assertEqual(len(client.sent), 1)
        chat_id, text, kw = client.sent[0]
        self.assertEqual((chat_id, kw["reply_to"], kw["parse_mode"]), (-100, 77, "html"))
        self.assertTrue(text.startswith("Да всё чётко, брат"))
        self.assertTrue(text.endswith('<a href="https://t.me/KNapasovich_bot">Кумар Бот</a>'))

        call = self.app.llm_calls[0]                      # ответ сгенерирован движком Кумара из бота
        self.assertIn("Ты — Кумар Напасович", call["system"])
        self.assertIn("АВТООТВЕТ ОТ ИМЕНИ ВЛАДЕЛЬЦА", call["system"])
        self.assertIn("как сам, бро?", call["prompt"])

        await on_incoming(InEvent("ещё сообщение", mid=78))      # внутри паузы 5 секунд
        self.assertEqual(len(client.sent), 1)

        off = CmdEvent(".автоответчик")
        await on_command(off)
        self.assertIn("выключен", off.edits[-1][0])

    async def test_comments_outreach_flow_end_to_end(self):
        import kumar_autoresponder_outreach as OUT
        await self.mgr._start_account(7)
        client = FakeTG.instances[0]
        on_command = next(cb for cb, ev in client.handlers if ev.kwargs.get("outgoing"))
        on_incoming = next(cb for cb, ev in client.handlers if ev.kwargs.get("incoming"))

        cmd = CmdEvent(".автоответчикг")
        cmd.is_private = False
        cmd.message = types.SimpleNamespace(reply_to=types.SimpleNamespace(reply_to_top_id=None, reply_to_msg_id=42))
        await on_command(cmd)
        self.assertIn("для комментариев включён", cmd.edits[-1][0])
        self.mgr.outreach._next_at.clear()

        class Commenter(Sender):
            id = 500
            contact = mutual_contact = deleted = is_self = False

        def incoming(text, chat_id, private, mid):
            ev = InEvent(text, chat_id=chat_id, mid=mid)
            ev.is_private = private
            ev.is_group, ev.is_channel = not private, not private
            ev.message.reply_to = types.SimpleNamespace(reply_to_top_id=None, reply_to_msg_id=42)
            async def get_sender():
                return Commenter()
            ev.get_sender = get_sender
            return ev

        client.sent.clear()
        await on_incoming(incoming("классный пост", -100, False, 60))
        self.assertEqual(len(client.sent), 1)
        self.assertIn(client.sent[0][1].split("\n\n")[0], OUT.GREETINGS)

        client.sent.clear()
        await on_incoming(incoming("привет, норм, сам как?", 500, True, 61))
        self.assertEqual(len(client.sent), 1)
        chat_id, text, kw = client.sent[0]
        self.assertEqual((chat_id, kw["reply_to"]), (500, 61))
        self.assertTrue(text.startswith("Да всё чётко, брат"))
        self.assertTrue(text.endswith("Кумар Бот</a>"))

    async def test_other_chats_are_not_answered(self):
        await self.mgr._start_account(7)
        client = FakeTG.instances[0]
        on_command = next(cb for cb, ev in client.handlers if ev.kwargs.get("outgoing"))
        on_incoming = next(cb for cb, ev in client.handlers if ev.kwargs.get("incoming"))
        await on_command(CmdEvent(".автоответчик", chat_id=-100))
        client.sent.clear()
        await on_incoming(InEvent("привет", chat_id=-999))
        self.assertEqual(client.sent, [])

    async def test_help_lists_the_command_and_custom_command_cannot_take_its_name(self):
        await self.mgr._start_account(7)
        client = FakeTG.instances[0]
        on_command = next(cb for cb, ev in client.handlers if ev.kwargs.get("outgoing"))
        ev = CmdEvent(".помощь")
        await on_command(ev)
        self.assertIn(".автоответчик", ev.edits[-1][0])

        import kumar_os_personal

        class B:
            ACCOUNT_AI = self.mgr
            async def save_memory_to_storage(self, **kw):
                return None

        with self.assertRaises(ValueError):
            await kumar_os_personal.create_command(B(), 7, "автоответчик", "что-то")

    async def test_restore_warns_when_telegram_api_keys_are_missing(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            for name in ("KUMAR_TG_API_ID", "KUMAR_TG_API_HASH", "TG_API_ID", "TG_API_HASH", "TELEGRAM_API_ID",
                         "TELEGRAM_API_HASH", "KUMAR_LOCAL_API_ID", "KUMAR_LOCAL_API_HASH"):
                os.environ.pop(name, None)
            with mock.patch("builtins.print") as printed:
                self.mgr._records().clear()
                await self.mgr.restore_active()
        self.assertTrue(any("KUMAR_TG_API_ID" in str(c.args[0]) for c in printed.call_args_list))


if __name__ == "__main__":
    unittest.main()
