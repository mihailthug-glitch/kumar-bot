"""Security and payload tests for Kumar Web Messenger."""
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

import kumar_web_messenger as messenger


class FakeClient:
    def __init__(self, connected=True):
        self.connected = connected

    def is_connected(self):
        return self.connected


class FakeManager:
    def __init__(self):
        self.records = {}
        self.clients = {}

    def _records(self):
        return self.records


class FakeBot:
    def __init__(self):
        self.ACCOUNT_AI = FakeManager()


class FakeSocket:
    def __init__(self):
        self.closed = False

    async def close(self, code, message):
        self.closed = True


class KumarWebMessengerTests(unittest.TestCase):
    def test_access_is_disabled_by_default(self):
        bot = FakeBot()
        self.assertIn("выключен", messenger._account_access_problem(bot, 100).lower())

    def test_access_requires_personal_account_running(self):
        bot = FakeBot()
        bot.ACCOUNT_AI.records["100"] = {"web_messenger_enabled": True, "enabled": False}
        self.assertIn("запусти", messenger._account_access_problem(bot, 100).lower())

    def test_access_requires_connected_client(self):
        bot = FakeBot()
        bot.ACCOUNT_AI.records["100"] = {"web_messenger_enabled": True, "enabled": True}
        bot.ACCOUNT_AI.clients[100] = FakeClient(connected=False)
        self.assertIn("не подключ", messenger._account_access_problem(bot, 100).lower())

    def test_users_cannot_fall_back_to_another_users_client(self):
        bot = FakeBot()
        bot.ACCOUNT_AI.records["100"] = {"web_messenger_enabled": True, "enabled": True}
        bot.ACCOUNT_AI.clients[100] = FakeClient()
        self.assertNotEqual(messenger._account_access_problem(bot, 200), "")

    def test_access_returns_only_the_owners_client(self):
        bot = FakeBot()
        bot.ACCOUNT_AI.records["100"] = {"web_messenger_enabled": True, "enabled": True}
        own = FakeClient()
        bot.ACCOUNT_AI.clients[100] = own
        self.assertIs(messenger._client_for(bot, 100), own)

    def test_marked_peer_id_is_preserved(self):
        dialog = SimpleNamespace(id=-1001234567890, entity=SimpleNamespace(id=1234567890))
        self.assertEqual(messenger._dialog_id(dialog), -1001234567890)

    def test_message_payload_has_no_session_or_secret_fields(self):
        msg = SimpleNamespace(
            id=5, raw_text="Привет", out=True,
            date=datetime(2026, 12, 22, tzinfo=timezone.utc),
            reply_to_msg_id=2, sender=None, media=None,
            photo=None, voice=False,
        )
        packed = messenger._pack_message(msg)
        self.assertEqual(packed["text"], "Привет")
        self.assertEqual(packed["reply_to"], 2)
        self.assertTrue(packed["out"])
        self.assertNotIn("session", packed)
        self.assertNotIn("api_hash", packed)

    def test_dialog_payload_uses_safe_display_fields(self):
        entity = SimpleNamespace(id=10, title="Team", username="team", broadcast=False,
                                 megagroup=True, gigagroup=False, bot=False,
                                 first_name=None, last_name=None)
        message = SimpleNamespace(raw_text="Последнее", date=None, media=None)
        dialog = SimpleNamespace(id=-10, entity=entity, name="Team",
                                 unread_count=3, message=message)
        packed = messenger._pack_dialog(dialog)
        self.assertEqual(packed["id"], -10)
        self.assertEqual(packed["kind"], "group")
        self.assertEqual(packed["unread"], 3)
        self.assertEqual(packed["last_text"], "Последнее")



class KumarWebMessengerAsyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_revoke_closes_websocket_even_without_database(self):
        uid = 909090
        socket = FakeSocket()
        previous_pool = messenger.POOL
        messenger.POOL = None
        messenger._WS_CLIENTS[uid].add(socket)
        try:
            with self.assertRaises(RuntimeError):
                await messenger.revoke_user_sessions(uid)
            self.assertTrue(socket.closed)
            self.assertNotIn(uid, messenger._WS_CLIENTS)
        finally:
            messenger.POOL = previous_pool
            messenger._WS_CLIENTS.pop(uid, None)


if __name__ == "__main__":
    unittest.main()
