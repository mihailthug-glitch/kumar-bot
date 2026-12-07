import asyncio
import unittest

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

import jarviss_auth
import jarviss_market_api
from test_kumar_market import FakeB


class ApiTests(unittest.TestCase):
    def test_wallet_and_buy_over_http(self):
        async def run():
            B = FakeB()
            B.get_user_economy(1)["balance"] = 5000
            saved = []

            async def save(force=False, reason=None):
                saved.append(reason)
            B.save_memory_to_storage = save
            tokens = {"Bearer good": 1, "Bearer acct": -7}

            async def auth(request):
                return tokens.get(request.headers.get("Authorization", ""))
            old = jarviss_auth.authenticate_request
            jarviss_auth.authenticate_request = auth
            try:
                app = web.Application()
                jarviss_market_api.register(app, B)
                async with TestClient(TestServer(app)) as c:
                    h = {"Authorization": "Bearer good"}
                    r = await c.post("/jarviss/wallet", json={"action": "balance"})
                    self.assertEqual(r.status, 401)
                    r = await c.post("/jarviss/wallet", json={"action": "balance"}, headers={"Authorization": "Bearer acct"})
                    self.assertEqual((r.status, (await r.json())["code"]), (403, "telegram_required"))
                    r = await c.post("/jarviss/wallet", json={"action": "balance"}, headers=h)
                    self.assertEqual((await r.json())["balance"], 5000)
                    body = {"action": "buy", "item_id": "co_rose", "op_id": "op-http-00001", "price": 1}
                    r1, r2 = await asyncio.gather(c.post("/jarviss/market", json=body, headers=h),
                                                   c.post("/jarviss/market", json=body, headers=h))
                    j1, j2 = await r1.json(), await r2.json()
                    self.assertTrue(j1["ok"] and j2["ok"])
                    self.assertEqual(sorted([j1["replayed"], j2["replayed"]]), [False, True])
                    r = await c.post("/jarviss/wallet", json={"action": "balance"}, headers=h)
                    self.assertEqual((await r.json())["balance"], 5000 - 1800)
                    r = await c.post("/jarviss/market", json={"action": "buy", "item_id": "av_crown", "op_id": "op-http-00002"}, headers=h)
                    j = await r.json()
                    self.assertEqual((r.status, j["msg"]), (402, "Недостаточно Napas для покупки"))
                    r = await c.post("/jarviss/market", json={"action": "equip", "item_id": "co_rose", "on": True}, headers=h)
                    self.assertTrue((await r.json())["ok"])
                    r = await c.post("/jarviss/market", json={"action": "inventory"}, headers=h)
                    self.assertTrue((await r.json())["items"][0]["active"])
                    self.assertIn("market_buy", saved)
            finally:
                jarviss_auth.authenticate_request = old
        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
