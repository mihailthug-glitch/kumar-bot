"""Социальные события уходят в ЛС бота: очередь, настройка, антиспам, отправка."""
import asyncio, unittest
import kumar_notify as N


class FakeBot:
    def __init__(self):
        self.sent = []
    async def send_message(self, chat_id, text):
        self.sent.append((chat_id, text))


class FakeB:
    def __init__(self):
        self.g = {}
        self.econ = {}
        self.bot = FakeBot()
    def get_global_data(self):
        return self.g
    def get_user_economy(self, uid):
        return self.econ.setdefault(int(uid), {})


class TgSocialTests(unittest.TestCase):
    def setUp(self):
        N._TG_LAST.clear()
        self.B = FakeB()

    def queued(self):
        return list(getattr(self.B, "_tg_outbox", []))

    def test_friend_request_is_queued_for_bot_dm(self):
        N.push(self.B, 5, kind="friend_request", title="Заявка в друзья", text="Ann хочет добавить вас в друзья")
        q = self.queued()
        self.assertEqual(len(q), 1)
        self.assertEqual(q[0][0], 5)
        self.assertIn("Ann хочет добавить", q[0][1])
        self.assertIn("Соцсеть", q[0][1])

    def test_message_notification_never_contains_message_text(self):
        N.push(self.B, 6, kind="message", title="Bob", text="секретный текст", ref="c1")
        q = self.queued()
        self.assertEqual(len(q), 1)
        self.assertIn("Bob", q[0][1])
        self.assertNotIn("секретный", q[0][1])

    def test_setting_off_blocks_telegram(self):
        self.B.econ[7] = {"notify_prefs": {"telegram_social": False}}
        N.push(self.B, 7, kind="follow", title="➕ Новая подписка", text="Ann")
        self.assertEqual(self.queued(), [])

    def test_cooldown_stops_spam_of_same_kind(self):
        for i in range(5):
            N.push(self.B, 8, kind="like", title="❤️ Лайк", text=f"u{i}", ref=f"p{i}")
        self.assertEqual(len(self.queued()), 1)

    def test_non_social_kind_not_duplicated_to_telegram(self):
        N.push(self.B, 9, kind="donate_granted", title="Донат", text="ok", ref="x")
        self.assertEqual(self.queued(), [])

    def test_flush_sends_and_empties_queue(self):
        N.push(self.B, 10, kind="friend_accept", title="Заявка принята", text="Ann принял(а)")
        sent = asyncio.run(N.flush_tg(self.B))
        self.assertEqual(sent, 1)
        self.assertEqual(self.B.bot.sent[0][0], 10)
        self.assertEqual(self.queued(), [])


if __name__ == "__main__":
    unittest.main()
