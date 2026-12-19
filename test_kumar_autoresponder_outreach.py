import random
import types
import unittest

import kumar_autoresponder as AR
import kumar_autoresponder_outreach as OUT


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def advance(self, s):
        self.t += s


class User:
    def __init__(self, uid=500, first="Аня", bot=False, contact=False, mutual=False):
        self.id, self.first_name, self.last_name = uid, first, None
        self.bot, self.contact, self.mutual_contact = bot, contact, mutual
        self.is_self = self.deleted = False


def msg(mid, text="классный пост", top=None, reply=None):
    rt = types.SimpleNamespace(reply_to_top_id=top, reply_to_msg_id=reply) if (top or reply) else None
    return types.SimpleNamespace(id=mid, message=text, raw_text=text, entities=[], action=None, via_bot_id=None,
                                 out=False, reply_to=rt)


class Ev:
    def __init__(self, chat_id=-100, text="классный пост", sender="default", private=False, mid=10, top=None,
                 reply=None, is_group=True, is_channel=True, out=False):
        self.chat_id, self.raw_text, self.out = chat_id, text, out
        self.is_private, self.is_group, self.is_channel = private, is_group and not private, is_channel and not private
        self.message = msg(mid, text, top, reply)
        self._sender = User() if sender == "default" else sender

    async def get_sender(self):
        return self._sender

    async def get_chat(self):
        return types.SimpleNamespace(title="Комменты")


class Client:
    def __init__(self, error=None, history=None):
        self.sent, self.error, self.history = [], error, history or []

    async def send_message(self, target, text, **kw):
        if self.error:
            raise self.error
        self.sent.append((target, text, kw))

    async def get_messages(self, chat_id, limit=None):
        return self.history


class PeerFloodError(Exception):
    pass


class FloodWaitError(Exception):
    def __init__(self, seconds):
        super().__init__("wait")
        self.seconds = seconds


class UserPrivacyRestrictedError(Exception):
    pass


def make(answer="Норм, а у тебя?"):
    s = types.SimpleNamespace(records={"7": {"enabled": True}}, saves=[], clock=Clock(), now=[1_700_000_000.0])

    async def ask(system, user, max_chars):
        return answer

    async def save(reason):
        s.saves.append(reason)

    s.ar = AR.Autoresponder(records=lambda: s.records, ask=ask, save=save, persona=lambda: "ПЕРСОНА",
                            clock=s.clock, now=lambda: s.now[0])
    s.out = OUT.Outreach(s.ar, rng=random.Random(1), clock=s.clock, now=lambda: s.now[0])
    s.client = Client()

    async def comment(uid=500, **kw):
        ev = Ev(sender=User(uid), **kw)
        return await s.out.on_incoming(7, s.client, ev)

    s.comment = comment
    return s


async def enable(s, **kw):
    return await s.out.command(7, Ev(text=".автоответчикг", **kw), "")


def pass_gap(s):
    s.clock.advance(OUT.MIN_GAP + OUT.GAP_JITTER + 1)


class CommandTests(unittest.IsolatedAsyncioTestCase):
    async def test_toggle_status_usage(self):
        s = make()
        self.assertIn("включён", await enable(s, top=42))
        mode = s.records["7"]["outreach"]["-100"]
        self.assertTrue(mode["active"])
        self.assertEqual((mode["thread"], mode["title"]), (42, "Комменты"))
        self.assertIn("Написано людям: <b>0</b>", await s.out.command(7, Ev(), "статус"))
        self.assertIn("и так выключен" if False else "Уже включён", await s.out.command(7, Ev(), "вкл"))
        self.assertEqual(await s.out.command(7, Ev(), "что"), OUT.USAGE)
        self.assertIn("выключен", await enable(s))
        self.assertNotIn("-100", s.records["7"]["outreach"])
        self.assertEqual(len(s.saves), 2)

    async def test_refused_in_private_chats_and_channel_itself(self):
        s = make()
        self.assertIn("комментариях", await s.out.command(7, Ev(chat_id=900, private=True), ""))
        self.assertIn("комментариях", await s.out.command(7, Ev(is_group=False, is_channel=True), ""))
        self.assertNotIn("outreach", s.records["7"])

    async def test_thread_limit(self):
        s = make()
        for i in range(OUT.MAX_THREADS):
            await enable(s, chat_id=-(i + 1))
        self.assertIn("Лимит", await enable(s, chat_id=-999))


class OutreachTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.s = make()
        await enable(self.s, top=42)
        pass_gap(self.s)

    async def test_greets_a_commenter_in_dm_with_bot_link(self):
        await self.s.comment(500, top=42)
        target, text, kw = self.s.client.sent[0]
        self.assertEqual(target.id, 500)
        self.assertEqual(kw["parse_mode"], "html")
        self.assertIn(text.split("\n\n")[0], OUT.GREETINGS)
        self.assertTrue(text.endswith('<a href="https://t.me/KNapasovich_bot">Кумар Бот</a>'))
        self.assertEqual(self.s.records["7"]["outreach_contacts"]["500"]["replied"], False)
        self.assertEqual(self.s.records["7"]["outreach"]["-100"]["sent"], 1)

    async def test_pause_between_messages_so_recipients_are_sampled(self):
        await self.s.comment(500, top=42)
        self.s.clock.advance(OUT.MIN_GAP - 1)
        await self.s.comment(501, top=42)
        self.assertEqual(len(self.s.client.sent), 1)
        pass_gap(self.s)
        await self.s.comment(502, top=42)
        self.assertEqual([t.id for t, _, _ in self.s.client.sent], [500, 502])

    async def test_one_message_per_person(self):
        await self.s.comment(500, top=42)
        pass_gap(self.s)
        await self.s.comment(500, top=42)
        self.assertEqual(len(self.s.client.sent), 1)

    async def test_skips_bots_contacts_self_and_other_threads(self):
        for user in (User(600, bot=True), User(601, contact=True), User(602, mutual=True), User(7)):
            await self.s.out.on_incoming(7, self.s.client, Ev(sender=user, top=42))
        await self.s.comment(603, top=99)             # другой пост
        await self.s.out.on_incoming(7, self.s.client, Ev(sender=None, top=42))
        self.assertEqual(self.s.client.sent, [])
        await self.s.comment(604, top=42)             # паузу пропуски не тратят
        self.assertEqual(len(self.s.client.sent), 1)

    async def test_skips_service_inline_and_autoreply_messages(self):
        for bad in (dict(action=object()), dict(via_bot_id=1)):
            ev = Ev(sender=User(610), top=42)
            ev.message.__dict__.update(bad)
            await self.s.out.on_incoming(7, self.s.client, ev)
        await self.s.comment(611, text="Привет\n\nКумар Бот", top=42)
        self.assertEqual(self.s.client.sent, [])

    async def test_daily_cap_and_reset_next_day(self):
        for i in range(OUT.DAILY_CAP):
            await self.s.comment(700 + i, top=42)
            pass_gap(self.s)
        self.assertEqual(len(self.s.client.sent), OUT.DAILY_CAP)
        await self.s.comment(800, top=42)
        self.assertEqual(len(self.s.client.sent), OUT.DAILY_CAP)
        self.s.now[0] += 86400
        await self.s.comment(801, top=42)
        self.assertEqual(len(self.s.client.sent), OUT.DAILY_CAP + 1)

    async def test_peer_flood_pauses_for_a_day(self):
        self.s.client.error = PeerFloodError()
        await self.s.comment(500, top=42)
        self.s.client.error = None
        pass_gap(self.s)
        await self.s.comment(501, top=42)
        self.assertEqual(self.s.client.sent, [])
        self.s.now[0] += OUT.SPAM_PAUSE + 1
        await self.s.comment(502, top=42)
        self.assertEqual(len(self.s.client.sent), 1)

    async def test_flood_wait_is_respected(self):
        self.s.client.error = FloodWaitError(300)
        await self.s.comment(500, top=42)
        self.s.client.error = None
        await self.s.comment(501, top=42)
        self.assertEqual(self.s.client.sent, [])
        self.s.now[0] += 301
        pass_gap(self.s)
        await self.s.comment(502, top=42)
        self.assertEqual(len(self.s.client.sent), 1)

    async def test_closed_dm_is_skipped_without_pause_and_not_retried(self):
        self.s.client.error = UserPrivacyRestrictedError()
        await self.s.comment(500, top=42)
        self.s.client.error = None
        await self.s.comment(500, top=42)             # тот же человек: не пробуем снова
        await self.s.comment(501, top=42)             # следующий можно сразу
        self.assertEqual([t.id for t, _, _ in self.s.client.sent], [501])

    async def test_contact_memory_is_capped(self):
        for i in range(OUT.MAX_CONTACTS + 5):
            self.s.out._remember(7, i, -100)
        contacts = self.s.records["7"]["outreach_contacts"]
        self.assertEqual(len(contacts), OUT.MAX_CONTACTS)
        self.assertNotIn("0", contacts)

    async def test_whole_group_mode_when_command_had_no_thread(self):
        s = make()
        await enable(s)                                # обычная группа: ветки нет
        pass_gap(s)
        await s.comment(500, top=77)
        self.assertEqual(len(s.client.sent), 1)


class ReplyFlowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.s = make()
        await enable(self.s, top=42)
        pass_gap(self.s)
        await self.s.comment(500, top=42)

    def dm(self, text, uid=500):
        return Ev(chat_id=uid, text=text, sender=User(uid), private=True, mid=5)

    async def test_reply_turns_the_dialog_into_a_normal_autoresponder(self):
        consumed = await self.s.out.on_incoming(7, self.s.client, self.dm("привет, норм"))
        self.assertFalse(consumed)                     # дальше отвечает обычный автоответчик
        state = self.s.records["7"]["autoresponder"]["500"]
        self.assertTrue(state["active"] and state["outreach"])
        self.assertEqual(state["title"], "Аня")
        self.assertEqual(self.s.records["7"]["outreach"]["-100"]["replied"], 1)
        self.s.client.sent.clear()
        self.assertTrue(await self.s.ar.on_incoming(7, self.s.client, self.dm("привет, норм")))
        _, text, kw = self.s.client.sent[0]
        self.assertTrue(text.startswith("Норм, а у тебя?"))
        self.assertTrue(text.endswith("Кумар Бот</a>"))
        self.assertEqual(kw["reply_to"], 5)

    async def test_stop_word_silences_forever(self):
        self.assertTrue(await self.s.out.on_incoming(7, self.s.client, self.dm("не пиши мне")))
        self.assertTrue(self.s.records["7"]["outreach_contacts"]["500"]["stop"])
        self.assertNotIn("500", self.s.records["7"]["autoresponder"] if "autoresponder" in self.s.records["7"] else {})
        self.assertTrue(await self.s.out.on_incoming(7, self.s.client, self.dm("привет")))
        self.assertEqual(self.s.client.sent[1:], [])

    async def test_stop_word_later_in_the_dialog_switches_it_off(self):
        await self.s.out.on_incoming(7, self.s.client, self.dm("привет"))
        self.assertTrue(await self.s.out.on_incoming(7, self.s.client, self.dm("всё, отстань")))
        self.assertNotIn("500", self.s.records["7"]["autoresponder"])

    async def test_strangers_dm_is_not_touched(self):
        self.assertFalse(await self.s.out.on_incoming(7, self.s.client, self.dm("привет", uid=999)))
        self.assertNotIn("999", self.s.records["7"].get("autoresponder", {}))

    async def test_dialog_limit(self):
        for i in range(OUT.MAX_DIALOGS):
            self.s.records["7"].setdefault("autoresponder", {})[f"x{i}"] = {"active": True, "outreach": True}
        self.assertTrue(await self.s.out.on_incoming(7, self.s.client, self.dm("привет")))
        self.assertNotIn("500", self.s.records["7"]["autoresponder"])

    async def test_dialogs_from_outreach_do_not_use_up_the_manual_chat_limit(self):
        for i in range(AR.MAX_CHATS + 3):
            self.s.records["7"].setdefault("autoresponder", {})[f"x{i}"] = {"active": True, "outreach": True}
        ev = Ev(chat_id=-555)
        self.assertIn("включён", await self.s.ar.command(7, ev, ""))

    async def test_own_outgoing_dm_is_ignored(self):
        self.assertFalse(await self.s.out.on_incoming(7, self.s.client, Ev(chat_id=500, private=True, out=True)))

    def test_stop_words(self):
        for t in ("стоп", "Отстань", "не пиши", "это спам", "STOP"):
            self.assertTrue(OUT.wants_stop(t), t)
        for t in ("привет", "остановка рядом", "стопроцентно", "как дела"):
            self.assertFalse(OUT.wants_stop(t), t)


if __name__ == "__main__":
    unittest.main()
