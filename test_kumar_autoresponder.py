import asyncio
import types
import unittest

import kumar_autoresponder as AR


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


class Sender:
    def __init__(self, first_name="Аня", bot=False):
        self.first_name = first_name
        self.last_name = None
        self.bot = bot


class Msg:
    def __init__(self, mid, text, out=False, entities=None, sender=None, action=None, via_bot_id=None):
        self.id = mid
        self.message = text
        self.raw_text = text
        self.out = out
        self.entities = entities or []
        self.sender = sender
        self.action = action
        self.via_bot_id = via_bot_id


class Event:
    def __init__(self, chat_id=-100, text="привет", mid=50, out=False, sender="default", entities=None,
                 is_channel=False, is_group=True, action=None, via_bot_id=None, title="Тестовый чат"):
        self.chat_id = chat_id
        self.out = out
        self.raw_text = text
        self.message = Msg(mid, text, out=out, entities=entities, action=action, via_bot_id=via_bot_id)
        self.is_channel = is_channel
        self.is_group = is_group
        self._sender = Sender() if sender == "default" else sender
        self._title = title

    async def get_sender(self):
        return self._sender

    async def get_chat(self):
        return types.SimpleNamespace(title=self._title)


class Client:
    def __init__(self, history=None, send_error=None):
        self.sent = []
        self.history = history or []
        self.send_error = send_error

    async def get_messages(self, chat_id, limit=None):
        return list(self.history)[:limit]

    async def send_message(self, chat_id, text, **kwargs):
        if self.send_error:
            raise self.send_error
        self.sent.append((chat_id, text, kwargs))


class FloodWait(Exception):
    def __init__(self, seconds):
        super().__init__("flood")
        self.seconds = seconds


def make(records=None, answer="Да нормально всё", ask=None):
    clock = Clock()
    state = types.SimpleNamespace(records=records if records is not None else {"7": {"enabled": True}},
                                  saves=[], asked=[])

    async def default_ask(system, user, max_chars):
        state.asked.append((system, user, max_chars))
        return answer

    async def save(reason):
        state.saves.append(reason)

    state.clock = clock
    state.ar = AR.Autoresponder(records=lambda: state.records, ask=ask or default_ask, save=save,
                                persona=lambda: "ПЕРСОНА КУМАРА", clock=clock, now=lambda: 1_700_000_000.0)
    return state


async def enable(state, chat_id=-100, own_id=7):
    return await state.ar.command(own_id, Event(chat_id=chat_id), "")


class CommandTests(unittest.IsolatedAsyncioTestCase):
    async def test_toggle_on_and_off_persists_each_time(self):
        s = make()
        on = await s.ar.command(7, Event(), "")
        self.assertIn("включён", on)
        chat = s.records["7"]["autoresponder"]["-100"]
        self.assertTrue(chat["active"])
        self.assertEqual(chat["title"], "Тестовый чат")
        self.assertEqual(s.saves, ["Автоответчик включён"])
        off = await s.ar.command(7, Event(), "")
        self.assertIn("выключен", off)
        self.assertNotIn("-100", s.records["7"]["autoresponder"])
        self.assertEqual(s.saves, ["Автоответчик включён", "Автоответчик выключен"])

    async def test_explicit_actions_status_and_usage(self):
        s = make()
        self.assertIn("и так выключен", await s.ar.command(7, Event(), "выкл"))
        self.assertIn("выключен. Включить", await s.ar.command(7, Event(), "статус"))
        self.assertIn("включён", await s.ar.command(7, Event(), "вкл"))
        self.assertIn("уже включён", await s.ar.command(7, Event(), "вкл"))
        self.assertIn("Ответов отправлено: <b>0</b>", await s.ar.command(7, Event(), "статус"))
        self.assertEqual(await s.ar.command(7, Event(), "что-то"), AR.USAGE)
        self.assertEqual(len(s.saves), 1)            # статус, повторы и справка ничего не сохраняют

    async def test_not_in_broadcast_channel_or_saved_messages(self):
        s = make()
        self.assertIn("каналах", await s.ar.command(7, Event(is_channel=True, is_group=False), ""))
        self.assertIn("Избранном", await s.ar.command(7, Event(chat_id=7), ""))
        self.assertNotIn("autoresponder", s.records["7"])
        self.assertEqual(s.saves, [])

    async def test_megagroup_is_allowed(self):
        s = make()
        self.assertIn("включён", await s.ar.command(7, Event(is_channel=True, is_group=True), ""))

    async def test_chat_limit(self):
        s = make()
        for i in range(AR.MAX_CHATS):
            await enable(s, chat_id=-(i + 1))
        saves = len(s.saves)
        self.assertIn("Лимит", await enable(s, chat_id=-999))
        self.assertNotIn("-999", s.records["7"]["autoresponder"])
        self.assertEqual(len(s.saves), saves)
        self.assertIn("выключен", await s.ar.command(7, Event(chat_id=-1), ""))   # после выключения место есть
        self.assertIn("включён", await enable(s, chat_id=-999))


class ReplyTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.s = make(answer="Норм, а у тебя как?")
        await enable(self.s)
        self.client = Client()

    async def test_replies_without_visible_bot_signature_and_keeps_loop_marker(self):
        ev = Event(text="как дела?", mid=321)
        self.assertTrue(await self.s.ar.on_incoming(7, self.client, ev))
        chat_id, text, kw = self.client.sent[0]
        self.assertEqual(chat_id, -100)
        self.assertEqual(kw["reply_to"], 321)
        self.assertEqual(kw["parse_mode"], "html")
        self.assertFalse(kw["link_preview"])
        self.assertTrue(text.startswith("Норм, а у тебя как?"))
        self.assertNotIn("Кумар Бот", text)
        self.assertNotIn("KNapasovich_bot", text)
        self.assertIn(AR.AUTO_REPLY_MARKER, text)
        self.assertTrue(AR.is_autoreply(Msg(322, text)))
        self.assertEqual(self.s.records["7"]["autoresponder"]["-100"]["count"], 1)

    async def test_answer_text_is_html_escaped(self):
        s = make(answer="a < b & <b>c</b>")
        await enable(s)
        await s.ar.on_incoming(7, self.client, Event())
        self.assertIn("a &lt; b &amp; &lt;b&gt;c&lt;/b&gt;", self.client.sent[0][1])

    async def test_uses_kumar_persona_rules_and_the_incoming_text(self):
        await self.s.ar.on_incoming(7, self.client, Event(text="сколько времени?"))
        system, user, _ = self.s.asked[0]
        self.assertTrue(system.startswith("ПЕРСОНА КУМАРА"))
        self.assertIn("АВТООТВЕТ ОТ ИМЕНИ ВЛАДЕЛЬЦА", system)
        self.assertIn("сколько времени?", user)
        self.assertIn("(Аня)", user)

    async def test_context_is_oldest_first_with_roles(self):
        history = [Msg(3, "и тебе привет", sender=Sender("Боря")),
                   Msg(2, "здарова", out=True),
                   Msg(1, "эй", sender=Sender("Аня"))]
        client = Client(history=history)
        await self.s.ar.on_incoming(7, client, Event(text="и тебе привет", mid=3))
        user = self.s.asked[0][1]
        self.assertLess(user.index("Аня: эй"), user.index("Владелец: здарова"))
        self.assertLess(user.index("Владелец: здарова"), user.index("Боря: и тебе привет"))

    async def test_five_second_cooldown(self):
        self.assertTrue(await self.s.ar.on_incoming(7, self.client, Event(mid=1)))
        self.s.clock.advance(4.9)
        self.assertFalse(await self.s.ar.on_incoming(7, self.client, Event(mid=2)))
        self.s.clock.advance(0.2)
        self.assertTrue(await self.s.ar.on_incoming(7, self.client, Event(mid=3)))
        self.assertEqual([kw["reply_to"] for _, _, kw in self.client.sent], [1, 3])

    async def test_cooldown_is_per_chat(self):
        await enable(self.s, chat_id=-200)
        self.assertTrue(await self.s.ar.on_incoming(7, self.client, Event(chat_id=-100)))
        self.assertTrue(await self.s.ar.on_incoming(7, self.client, Event(chat_id=-200)))

    async def test_no_reply_in_chat_without_autoresponder_or_for_other_account(self):
        self.assertFalse(await self.s.ar.on_incoming(7, self.client, Event(chat_id=-555)))
        self.assertFalse(await self.s.ar.on_incoming(8, self.client, Event(chat_id=-100)))
        self.assertEqual(self.client.sent, [])
        self.assertEqual(self.s.asked, [])

    async def test_turning_off_stops_replies(self):
        await self.s.ar.command(7, Event(), "")
        self.assertFalse(await self.s.ar.on_incoming(7, self.client, Event()))
        self.assertEqual(self.client.sent, [])

    async def test_private_dialog_works(self):
        await enable(self.s, chat_id=4242)
        ev = Event(chat_id=4242, is_group=False, is_channel=False, text="йо")
        self.assertTrue(await self.s.ar.on_incoming(7, self.client, ev))
        self.assertEqual(self.client.sent[0][0], 4242)


class IgnoreTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.s = make()
        await enable(self.s)
        self.client = Client()

    async def assertIgnored(self, event):
        self.assertFalse(await self.s.ar.on_incoming(7, self.client, event))
        self.assertEqual(self.client.sent, [])
        self.assertEqual(self.s.asked, [])

    async def test_own_outgoing_message(self):
        await self.assertIgnored(Event(out=True))

    async def test_empty_text_and_bot_commands(self):
        await self.assertIgnored(Event(text=""))
        await self.assertIgnored(Event(text="   "))
        await self.assertIgnored(Event(text="/start"))

    async def test_messages_from_bots_and_unknown_senders(self):
        await self.assertIgnored(Event(sender=Sender("Бот", bot=True)))
        await self.assertIgnored(Event(sender=None))

    async def test_broadcast_channel_posts_service_and_inline_bot_messages(self):
        await self.assertIgnored(Event(is_channel=True, is_group=False))
        await self.assertIgnored(Event(action=object()))
        await self.assertIgnored(Event(via_bot_id=123))

    async def test_other_kumar_autoreplies_are_ignored_so_two_autoresponders_cannot_loop(self):
        link = types.SimpleNamespace(url="https://t.me/KNapasovich_bot")
        await self.assertIgnored(Event(text="Привет, как сам?\n\nКумар Бот", entities=[link]))
        await self.assertIgnored(Event(text="Привет\n\nКумар Бот"))           # подпись без сущности

    async def test_ignored_message_does_not_consume_the_cooldown(self):
        await self.assertIgnored(Event(sender=Sender("Бот", bot=True)))
        self.assertTrue(await self.s.ar.on_incoming(7, self.client, Event()))


class FailureTests(unittest.IsolatedAsyncioTestCase):
    async def test_ai_failure_sends_nothing_and_retries_after_cooldown(self):
        calls = []

        async def flaky(system, user, max_chars):
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError("все провайдеры недоступны")
            return "Теперь отвечаю"

        s = make(ask=flaky)
        await enable(s)
        client = Client()
        self.assertFalse(await s.ar.on_incoming(7, client, Event()))
        self.assertEqual(client.sent, [])
        s.clock.advance(2)
        self.assertFalse(await s.ar.on_incoming(7, client, Event()))     # пауза держится и после ошибки ИИ
        self.assertEqual(len(calls), 1)
        s.clock.advance(3.1)
        self.assertTrue(await s.ar.on_incoming(7, client, Event()))
        self.assertIn("Теперь отвечаю", client.sent[0][1])

    async def test_engine_error_text_is_never_posted_to_a_chat(self):
        s = make(answer="Сейчас не удалось получить ответ от AI-провайдеров. Попробуй ещё раз.\n\n🧾 Технический отчёт #AB12")
        await enable(s)
        client = Client()
        self.assertFalse(await s.ar.on_incoming(7, client, Event()))
        self.assertEqual(client.sent, [])

    async def test_slow_ai_is_cut_off_by_timeout(self):
        async def hang(system, user, max_chars):
            await asyncio.sleep(30)

        old = AR.LLM_TIMEOUT
        AR.LLM_TIMEOUT = 0.05
        self.addCleanup(setattr, AR, "LLM_TIMEOUT", old)
        s = make(ask=hang)
        await enable(s)
        client = Client()
        self.assertFalse(await s.ar.on_incoming(7, client, Event()))
        self.assertEqual(client.sent, [])

    async def test_send_error_pauses_the_chat(self):
        s = make()
        await enable(s)
        client = Client(send_error=PermissionError("no rights"))
        self.assertFalse(await s.ar.on_incoming(7, client, Event()))
        client.send_error = None
        s.clock.advance(30)
        self.assertFalse(await s.ar.on_incoming(7, client, Event()))
        s.clock.advance(30.1)
        self.assertTrue(await s.ar.on_incoming(7, client, Event()))
        self.assertEqual(s.records["7"]["autoresponder"]["-100"]["count"], 1)

    async def test_flood_wait_is_respected(self):
        s = make()
        await enable(s)
        client = Client(send_error=FloodWait(120))
        self.assertFalse(await s.ar.on_incoming(7, client, Event()))
        client.send_error = None
        s.clock.advance(119)
        self.assertFalse(await s.ar.on_incoming(7, client, Event()))
        s.clock.advance(1.1)
        self.assertTrue(await s.ar.on_incoming(7, client, Event()))

    async def test_messages_during_generation_are_skipped_not_queued(self):
        gate = asyncio.Event()
        calls = []

        async def slow(system, user, max_chars):
            calls.append(1)
            await gate.wait()
            return "Ответ"

        s = make(ask=slow)
        await enable(s)
        client = Client()
        first = asyncio.create_task(s.ar.on_incoming(7, client, Event(mid=1)))
        for _ in range(5):
            await asyncio.sleep(0)
        self.assertFalse(await s.ar.on_incoming(7, client, Event(mid=2)))
        gate.set()
        self.assertTrue(await first)
        self.assertEqual(len(calls), 1)
        self.assertEqual([kw["reply_to"] for _, _, kw in client.sent], [1])


class CleanReplyTests(unittest.TestCase):
    def test_strips_code_markdown_links_and_own_signature(self):
        raw = "**Привет**! Глянь https://example.com ```print(1)``` `ок`\n\n\n\nКумар Бот"
        out = AR.clean_reply(raw)
        self.assertEqual(out, "Привет! Глянь ок")
        self.assertNotIn("http", out)

    def test_long_answers_are_cut_at_a_sentence(self):
        raw = "Это предложение. " * 80
        out = AR.clean_reply(raw)
        self.assertLessEqual(len(out), AR.MAX_REPLY_CHARS)
        self.assertTrue(out.endswith("."))

    def test_empty_and_engine_errors_become_empty(self):
        self.assertEqual(AR.clean_reply(None), "")
        self.assertEqual(AR.clean_reply("   "), "")
        self.assertEqual(AR.clean_reply("Не могу помочь с этой формулировкой."), "")

    def test_legacy_signature_is_still_removed_and_recognized(self):
        self.assertTrue(AR.is_autoreply(Msg(1, "старый ответ\\n\\nКумар Бот")))
        self.assertEqual(AR.clean_reply("Привет\\n\\nКумар Бот"), "Привет")
        self.assertEqual(AR.COOLDOWN, 5.0)


if __name__ == "__main__":
    unittest.main()
