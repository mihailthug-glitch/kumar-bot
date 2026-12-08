"""Tests for the single shared Kumar CHAT conversation."""
import unittest

import kumar_messenger


class FakeBackend:
    def __init__(self):
        self.data = {}

    def get_global_data(self):
        return self.data

    def get_user_economy(self, uid):
        return {}


class GlobalChatTests(unittest.TestCase):
    def test_one_shared_room_attaches_all_accounts(self):
        backend = FakeBackend()
        first = kumar_messenger.ensure_global_chat(backend, [-11, -12])
        second = kumar_messenger.ensure_global_chat(backend, [-11, -12, -13])

        root = kumar_messenger.root(backend)
        self.assertEqual(first["id"], kumar_messenger.GLOBAL_CHAT_ID)
        self.assertEqual(second["id"], first["id"])
        self.assertEqual(root["conversations"][first["id"]]["type"], "global")
        self.assertEqual(set(root["members"][first["id"]]), {"-11", "-12", "-13"})
        self.assertIn(first["id"], root["user_index"]["-11"])
        self.assertIn(first["id"], root["user_index"]["-13"])

    def test_kumar_announcement_is_server_authored(self):
        backend = FakeBackend()
        kumar_messenger.ensure_global_chat(backend, [-21, -22])
        result = kumar_messenger.send_system_message(backend, "Проверка Kumar CHAT")
        packed = kumar_messenger._pack_message(backend, result["message"], -21)

        self.assertEqual(packed["text"], "Проверка Kumar CHAT")
        self.assertEqual(packed["author"]["name"], "KUMAR")
        self.assertTrue(packed["author"]["system"])
        self.assertEqual(packed["author"]["id"], 0)

    def test_empty_announcement_is_rejected(self):
        backend = FakeBackend()
        kumar_messenger.ensure_global_chat(backend, [-31])
        with self.assertRaises(Exception):
            kumar_messenger.send_system_message(backend, "   ")


if __name__ == "__main__":
    unittest.main()
