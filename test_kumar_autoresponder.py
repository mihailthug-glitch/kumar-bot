import asyncio
import types
import unittest
from unittest.mock import patch

import kumar_autoresponder as AR


class Sender:
    def __init__(self, name="Аня", bot=False):
        self.first_name, self.last_name, self.bot = name, None, bot


class Msg:
    def __init__(self, mid, text, *, out=False, reply_to=None, sender_id=None):
        self.id, self.raw_text, self.message = mid, text, text
        self.out, self.reply_to_msg_id, self.sender_id = out, reply_to, sender_id
        self.entities, self.action, self.via_bot_id = [], None, None


class Event:
    def __init__(self, mid, text, *, chat=-100, reply_to=None, mentioned=False):
        self.chat_id, self.out, self.raw_text = chat, False, text
        self.message = Msg(mid, text, reply_to=reply_to)
        self.is_channel, self.is_group, self.mentioned = False, True, mentioned
        self._sender = Sender()

    async def get_sender(self):
        return self._sender

    async def get_chat(self):
        return types.SimpleNamespace(title="Тест")


class Client:
    def __init__(self):
        self.sent, self.history = [], {}
        self.me_calls = 0

    async def get_me(self):
        self.me_calls += 1
        return types.SimpleNamespace(username="kumar")

    async def get_messages(self, chat, limit=None, ids=None):
        if ids is not None:
            return self.history.get(ids)
        return list(self.history.values())[:limit]

    async def send_message(self, chat, text, **kwargs):
        self.sent.append((chat, text, kwargs))


def make():
    records = {"7": {"autoresponder": {"-100": {"active": True, "count": 0}}}}
    asked = []

    async def ask(system, user, max_chars):
        asked.append((system, user, max_chars))
        return "Ответ Кумара"

    async def save(_):
        pass

    ar = AR.Autoresponder(lambda: records, ask, save, persona=lambda: "GLOBAL PERSONA")
    return ar, records, asked


async def flush(ar, key=(7, -100)):
    task = ar._workers.get(key)
    if task:
        await task


class ScoringTests(unittest.IsolatedAsyncioTestCase):
    async def test_user_weights_are_exact(self):
        ar, _, _ = make()
        client = Client()
        score, category = await ar._score_candidate(client, 7, Event(1, "ахах, вот это поворот"), Msg(1, "ахах, вот это поворот"), "ахах, вот это поворот")
        self.assertEqual((score, category), (80, "joke_or_insight"))
        score, category = await ar._score_candidate(client, 7, Event(2, "ты где?"), Msg(2, "ты где?"), "ты где?")
        self.assertEqual((score, category), (70, "direct_question"))
        score, category = await ar._score_candidate(client, 7, Event(3, "привет всем"), Msg(3, "привет всем"), "привет всем")
        self.assertEqual((score, category), (65, "ordinary"))

    async def test_mention_and_reply_to_own_message_outrank_categories(self):
        ar, _, _ = make()
        client = Client()
        score, category = await ar._score_candidate(client, 7, Event(1, "эй @kumar"), Msg(1, "эй @kumar"), "эй @kumar")
        self.assertEqual((score, category), (AR.SCORE_MENTION, "mention"))
        client.history[99] = Msg(99, "сообщение Кумара", out=True, sender_id=7)
        event = Event(2, "ответ", reply_to=99)
        score, category = await ar._score_candidate(client, 7, event, event.message, "ответ")
        self.assertEqual((score, category), (AR.SCORE_REPLY_TO_KUMAR, "reply_to_kumar"))
        self.assertEqual(client.me_calls, 1)  # username fetched once and cached

    async def test_non_kumar_reply_is_not_boosted(self):
        ar, _, _ = make()
        client = Client()
        client.history[9] = Msg(9, "чужое сообщение", sender_id=42)
        event = Event(2, "ответ", reply_to=9)
        score, category = await ar._score_candidate(client, 7, event, event.message, "ответ")
        self.assertEqual((score, category), (65, "ordinary"))


class QueueTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.ar, self.records, self.asked = make()
        self.client = Client()
        self.old_debounce = AR.BATCH_DEBOUNCE
        AR.BATCH_DEBOUNCE = 0
        self.addCleanup(setattr, AR, "BATCH_DEBOUNCE", self.old_debounce)

    async def test_burst_is_bounded_and_only_one_worker_per_chat(self):
        await asyncio.gather(*(self.ar.on_incoming(7, self.client, Event(i, f"обычное сообщение {i}"))
                               for i in range(1, 1001)))
        self.assertLessEqual(len(self.ar._buffers[(7, -100)]), AR.MAX_CANDIDATES)
        # Worker может уже закончить после того, как отправил единственный ответ на пачку.
        self.assertLessEqual(len(self.ar._workers), 1)
        await asyncio.sleep(0.05)
        self.assertEqual(len(self.client.sent), 1)
        self.assertEqual(self.records["7"]["autoresponder"]["-100"]["count"], 1)
        self.ar._buffers[(7, -100)].clear()
        task = self.ar._workers.get((7, -100))
        if task:
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task

    async def test_reply_and_mention_candidates_are_kept_when_they_are_latest(self):
        self.client.history[500] = Msg(500, "написал Кумар", out=True, sender_id=7)
        await asyncio.gather(*(self.ar.on_incoming(7, self.client, Event(i, f"обычное {i}"))
                               for i in range(1, 70)))
        await self.ar.on_incoming(7, self.client, Event(100, "эй @kumar"))
        await self.ar.on_incoming(7, self.client, Event(101, "ответ", reply_to=500))
        buf = self.ar._buffers[(7, -100)]
        self.assertLessEqual(len(buf), AR.MAX_CANDIDATES)
        self.assertIn("reply_to_kumar", [x["category"] for x in buf])
        self.assertIn("mention", [x["category"] for x in buf])
        self.ar._buffers[(7, -100)].clear()
        for task in list(self.ar._workers.values()):
            task.cancel()
        await asyncio.gather(*list(self.ar._workers.values()), return_exceptions=True)

    async def test_duplicate_message_ids_are_deduplicated(self):
        event = Event(12, "привет")
        await self.ar.on_incoming(7, self.client, event)
        await self.ar.on_incoming(7, self.client, event)
        self.assertEqual(len(self.ar._buffers[(7, -100)]), 1)
        await flush(self.ar)
        self.assertEqual(len(self.client.sent), 1)

    async def test_messages_arriving_during_generation_are_buffered(self):
        gate = asyncio.Event()
        calls = []

        async def slow(system, user, max_chars):
            calls.append(1)
            await gate.wait()
            return "Готово"

        self.ar._ask = slow
        first = asyncio.create_task(self.ar.on_incoming(7, self.client, Event(1, "первое")))
        await asyncio.sleep(0.02)
        await self.ar.on_incoming(7, self.client, Event(2, "второе, ахах"))
        self.assertEqual(len(self.ar._buffers[(7, -100)]), 1)
        gate.set()
        await first
        # Убираем второй кандидат после проверки буферизации и останавливаем worker до cooldown.
        self.ar._buffers[(7, -100)].clear()
        task = self.ar._workers.get((7, -100))
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        self.assertEqual(len(calls), 1)


    async def test_each_cooldown_cycle_answers_only_the_latest_message(self):
        old_cooldown = AR.COOLDOWN
        AR.COOLDOWN = 0.04
        self.addCleanup(setattr, AR, "COOLDOWN", old_cooldown)

        await self.ar.on_incoming(7, self.client, Event(1, "первое сообщение"))
        for _ in range(100):
            if self.client.sent:
                break
            await asyncio.sleep(0.005)
        self.assertEqual(len(self.client.sent), 1)
        self.assertEqual(self.client.sent[0][2]["reply_to"], 1)

        # Даже если обработчики завершились не по порядку, побеждает последнее сообщение Telegram.
        await self.ar.on_incoming(7, self.client, Event(3, "самое последнее сообщение"))
        await self.ar.on_incoming(7, self.client, Event(2, "старое во время КД"))
        for _ in range(100):
            if len(self.client.sent) >= 2:
                break
            await asyncio.sleep(0.005)

        self.assertEqual(len(self.client.sent), 2)
        self.assertEqual(self.client.sent[1][2]["reply_to"], 3)
        self.assertEqual(self.ar._buffers.get((7, -100), []), [])
        task = self.ar._workers.get((7, -100))
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def test_reply_to_kumar_beats_newer_ordinary_message_after_cooldown(self):
        old_cooldown = AR.COOLDOWN
        AR.COOLDOWN = 0.04
        self.addCleanup(setattr, AR, "COOLDOWN", old_cooldown)
        self.client.history[77] = Msg(77, "сообщение Кумара", out=True, sender_id=7)

        await self.ar.on_incoming(7, self.client, Event(1, "обычное первое сообщение"))
        for _ in range(100):
            if self.client.sent:
                break
            await asyncio.sleep(0.005)
        self.assertEqual(len(self.client.sent), 1)

        # Реплай на сообщение Кумара старше обычного сообщения, но должен победить его.
        await self.ar.on_incoming(7, self.client, Event(2, "ответ Кумару", reply_to=77))
        await self.ar.on_incoming(7, self.client, Event(3, "более новое обычное сообщение"))
        for _ in range(100):
            if len(self.client.sent) >= 2:
                break
            await asyncio.sleep(0.005)

        self.assertEqual(len(self.client.sent), 2)
        self.assertEqual(self.client.sent[1][2]["reply_to"], 2)
        task = self.ar._workers.get((7, -100))
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def test_one_response_per_chat_and_context_uses_kumar_role(self):
        self.client.history[50] = Msg(50, "предыдущий ответ", out=True, sender_id=7)
        await self.ar.on_incoming(7, self.client, Event(1, "что думаешь?"))
        await flush(self.ar)
        self.assertEqual(len(self.client.sent), 1)
        system, user, _ = self.asked[0]
        self.assertIn("самостоятельный участник чата", system)
        self.assertNotIn("ОТ ИМЕНИ ВЛАДЕЛЬЦА", system)
        self.assertNotIn("Владелец:", user)
        self.assertIn("Кумар: предыдущий ответ", user)

    async def test_other_chat_has_independent_worker(self):
        self.records["7"]["autoresponder"]["-200"] = {"active": True, "count": 0}
        await asyncio.gather(self.ar.on_incoming(7, self.client, Event(1, "первый", chat=-100)),
                             self.ar.on_incoming(7, self.client, Event(2, "второй", chat=-200)))
        tasks = list(self.ar._workers.values())
        if tasks:
            await asyncio.gather(*tasks)
        self.assertEqual({chat for chat, _, _ in self.client.sent}, {-100, -200})
        self.assertEqual(len(self.client.sent), 2)


class CompatibilityTests(unittest.TestCase):
    def test_outreach_compatibility_signature_remains(self):
        self.assertIn("KNapasovich_bot", AR.signature_html())

    def test_clean_reply_keeps_legacy_marker_behavior(self):
        self.assertEqual(AR.clean_reply("Привет\n\nКумар Бот"), "Привет")
        self.assertEqual(AR.clean_reply("Кумар: Привет, народ!"), "Привет, народ!")
        self.assertEqual(AR.clean_reply("  Кумар :\nКак дела?"), "Как дела?")
        self.assertEqual(AR.clean_reply("КУМАР： Всё под контролем."), "Всё под контролем.")
        self.assertEqual(AR.clean_reply("Сейчас не удалось получить ответ от AI"), "")
        self.assertEqual(AR.clean_reply("Смотри https://example.com/page и www.test.org"), "Смотри и")
        self.assertEqual(AR.clean_reply("Пиши сюда: t.me/kumar_news или telegram.me/channel"), "Пиши сюда: или")
        self.assertEqual(AR.clean_reply("Вот [полезная статья](https://example.com/a)"), "Вот полезная статья")
        self.assertEqual(AR.clean_reply("Канал @some_channel, сайт example.org"), "Канал , сайт")
        self.assertEqual(AR.clean_reply('<a href="https://example.com">открой</a>'), "открой")

    def test_persona_is_local_to_autoresponder_rules(self):
        self.assertIn("самостоятельный участник чата", AR.RULES)
        self.assertIn("не владелец и не администратор", AR.RULES)
        self.assertIn("можешь материться", AR.RULES)
        self.assertIn("пошлые шутки", AR.RULES)
        self.assertIn("шуточные, театральные угрозы", AR.RULES)
        self.assertIn("никаких реальных обещаний насилия", AR.RULES)


if __name__ == "__main__":
    unittest.main()
