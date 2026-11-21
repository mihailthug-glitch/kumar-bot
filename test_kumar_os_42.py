import unittest
import asyncio
from kumar_os_v4_state import ensure_v4_fields
from kumar_os_arena import start as arena_start, guess as arena_guess
from kumar_webapp import KumarWebApi

class DummyBot:
    def __init__(self):
        self.economy = {
            "700": {"nickname": "Алиса", "os_username": "alice", "balance": 500, "os_plan": "pro"},
            "701": {"nickname": "Боб", "os_username": "bob", "balance": 900, "os_plan": "free"},
            "900": {"nickname": "Админ", "os_role": "admin", "os_admin_perms": {"users_view": True}, "balance": 0},
        }
    def get_global_data(self): return {"economy": self.economy}
    def get_user_economy(self, uid, *_): return self.economy.setdefault(str(uid), {})
    def is_admin(self, uid): return uid == 900

class KumarOS42Tests(unittest.TestCase):
    def test_arena_reward_is_100000_and_paid_once(self):
        econ = {"balance": 123, "os_plan": "free"}
        ensure_v4_fields(econ, now=2_000_000_000)
        arena_start(econ, 2_000_000_000)
        econ["os_arena"]["code"] = "0427"
        result = arena_guess(econ, "0427", 2_000_000_000)
        self.assertTrue(result["won"])
        self.assertEqual(result["arena"]["reward"], 100_000)
        self.assertEqual(econ["balance"], 100_123)
        with self.assertRaises(ValueError): arena_guess(econ, "0427", 2_000_000_000)
        self.assertEqual(econ["balance"], 100_123)

    def test_admin_directory_searches_name_username_and_id(self):
        async def run():
            bot = DummyBot(); api = KumarWebApi(bot); tg = {"id": 900, "first_name": "Admin"}
            admin_econ = api._econ(tg); ensure_v4_fields(admin_econ)
            by_name = await api._act_os_v4(tg, {"query": "алиса", "page": 0}, admin_econ, 900, "v4_admin_users")
            self.assertEqual([u["id"] for u in by_name["users"]], [700])
            by_username = await api._act_os_v4(tg, {"query": "@bob", "page": 0}, admin_econ, 900, "v4_admin_users")
            self.assertEqual([u["id"] for u in by_username["users"]], [701])
            by_id = await api._act_os_v4(tg, {"query": "700", "page": 0}, admin_econ, 900, "v4_admin_users")
            self.assertEqual([u["id"] for u in by_id["users"]], [700])
        asyncio.run(run())

    def test_regular_user_cannot_open_admin_directory(self):
        async def run():
            bot = DummyBot(); api = KumarWebApi(bot); tg = {"id": 700, "first_name": "Alice"}
            econ = api._econ(tg)
            with self.assertRaises(Exception):
                await api._act_os_v4(tg, {"query": ""}, econ, 700, "v4_admin_users")
        asyncio.run(run())

if __name__ == "__main__": unittest.main()
