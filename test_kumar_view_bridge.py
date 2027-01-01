"""Проверка моста чтения через POST {_view:true} в диспетчере мини-аппа."""
import asyncio, unittest
from unittest.mock import patch
import kumar_webapp as W


class FakeB:
    BOT_TOKEN = "x"
    def __init__(self):
        self.data = {}
    def accrue_kebab_shops(self):
        return False
    def get_user_economy(self, uid):
        return self.data.setdefault(str(uid), {})


class FakeApi:
    def __init__(self, B):
        self.B = B
        self.calls = []
    async def get_feed(self, tg, body):
        self.calls.append(("get", body)); return {"posts": [], "ok": True}
    async def act_feed(self, tg, body):
        self.calls.append(("act", body)); return {"ok": True}
    async def _save(self):
        self.calls.append(("save", None))
    def snapshot(self, tg):
        return {}


class ViewBridgeTests(unittest.TestCase):
    def setUp(self):
        self._orig = W.validate_init_data
        W.validate_init_data = lambda raw, token: {"id": 7}
        self.B = FakeB()
        self.api = FakeApi(self.B)
        self.limiter = W.RateLimiter(limit=100, window=10.0)

    def tearDown(self):
        W.validate_init_data = self._orig

    def run_dispatch(self, method, body):
        # Navigation contract only; real holiday awards are tested separately
        # with a synthetic Warsaw clock in test_kumar_newyear_event.
        with patch.object(W.NY, "active", return_value=False):
            return asyncio.run(W.dispatch(self.api, self.limiter, method, "feed", "tma x", body))

    def test_view_post_goes_to_get_handler_without_saving(self):
        status, res = self.run_dispatch("POST", {"_view": True, "section": "feed"})
        self.assertEqual(status, 200)
        self.assertTrue(res.get("ok"))
        self.assertEqual(self.api.calls[0][0], "get")
        self.assertNotIn("save", [c[0] for c in self.api.calls])

    def test_plain_post_still_goes_to_act_handler(self):
        self.run_dispatch("POST", {"action": "react", "id": "p1"})
        self.assertEqual(self.api.calls[0][0], "act")
        self.assertIn("save", [c[0] for c in self.api.calls])

    def test_get_still_works(self):
        status, _ = self.run_dispatch("GET", {})
        self.assertEqual(status, 200)
        self.assertEqual(self.api.calls[0][0], "get")


if __name__ == "__main__":
    unittest.main()
