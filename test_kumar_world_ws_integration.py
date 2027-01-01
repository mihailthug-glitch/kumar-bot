"""Kumar World: интеграционные тесты с настоящим aiohttp-сервером и настоящими WebSocket-клиентами.

Запускаются только там, где установлен aiohttp (он уже в requirements.txt, как зависимость сервера).
В песочнице без aiohttp пропускаются, это не заменяет прогон в боевом окружении.
"""
import asyncio
import unittest
from unittest import mock

try:
    import aiohttp  # noqa: F401
    from aiohttp import web
    from aiohttp.test_utils import TestServer
    HAVE_AIOHTTP = True
except ImportError:
    HAVE_AIOHTTP = False

if HAVE_AIOHTTP:
    import kumar_evolution as E
    import kumar_webapp as W
    from test_kumar_world_api import FakeBot, make_init


@unittest.skipUnless(HAVE_AIOHTTP, "aiohttp не установлен: интеграционные тесты не запускаются")
class WsIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.B = FakeBot()
        st = E.ensure_state(self.B.root, self.B.now)
        for bid in ("park", "bank"):
            st["buildings"][bid]["level"] = 3
        self.st = st
        # сохранение на диск не нужно в тестах
        self._save_patch = mock.patch.object(W.KumarWebApi, "_save", mock.AsyncMock())
        self.save_mock = self._save_patch.start()   # полное сохранение состояния не должно вызываться realtime-путём
        # позиции: настоящая PostgreSQL (kumar_kv), если задан DATABASE_URL; иначе in-memory замена
        import os
        from types import SimpleNamespace
        dsn = os.environ.get("DATABASE_URL", "").strip()
        if dsn:
            from kumar_storage import PgKV
            self.primary = PgKV(dsn)
        else:
            from test_kumar_world_persistence import FakePrimary
            self.primary = FakePrimary()
        self.B.STORAGE = SimpleNamespace(primary=self.primary)
        self.server = None
        self.session = aiohttp.ClientSession()
        await self._start()

    async def asyncTearDown(self):
        await self.session.close()
        if self.server:
            await self.server.close()
        self._save_patch.stop()

    async def _start(self):
        app = web.Application()
        W.register(app, self.B, world_enabled=True)
        self.server = TestServer(app)
        await self.server.start_server()

    async def _restart(self):
        await self.server.close()
        await self._start()

    def origin(self):
        return str(self.server.make_url("/").origin())

    async def issue_ticket(self, uid, name="Тест", token=None):
        init = make_init(uid, name, token=token) if token else make_init(uid, name)
        headers = {"Authorization": "tma " + init, "Origin": self.origin()}
        async with self.session.post(self.server.make_url("/ws-ticket"), headers=headers) as response:
            payload = await response.json()
            return response.status, payload

    async def connect(self, uid):
        status, payload = await self.issue_ticket(uid)
        self.assertEqual(status, 200, payload)
        ws_url = self.server.make_url("/ws").with_query(ticket=payload["ticket"])
        ws = await self.session.ws_connect(ws_url, origin=self.origin())
        hello = await ws.receive_json(timeout=3)
        self.assertEqual(hello["t"], "hello")
        return ws, hello

    async def recv_type(self, ws, t, timeout=3):
        while True:
            m = await ws.receive_json(timeout=timeout)
            if m["t"] == t:
                return m

    # --- авторизация ---

    async def test_unauthenticated_client_is_rejected(self):
        status, payload = await self.issue_ticket(1, "x", token="999:WRONG")
        self.assertEqual(status, 401)
        self.assertFalse(payload.get("ok"))

    async def test_websocket_ticket_is_one_time(self):
        status, payload = await self.issue_ticket(1)
        self.assertEqual(status, 200)
        url = self.server.make_url("/ws").with_query(ticket=payload["ticket"])
        ws = await self.session.ws_connect(url, origin=self.origin())
        await ws.receive_json(timeout=3)
        await ws.close()
        with self.assertRaises(aiohttp.WSServerHandshakeError) as ctx:
            await self.session.ws_connect(url, origin=self.origin())
        self.assertEqual(ctx.exception.status, 401)

    async def test_websocket_rejects_foreign_origin(self):
        status, payload = await self.issue_ticket(1)
        self.assertEqual(status, 200)
        url = self.server.make_url("/ws").with_query(ticket=payload["ticket"])
        with self.assertRaises(aiohttp.WSServerHandshakeError) as ctx:
            await self.session.ws_connect(url, origin="https://attacker.example")
        self.assertEqual(ctx.exception.status, 403)

    # --- два игрока: видимость, движение, отключение, переподключение ---

    async def test_two_players_see_each_other_and_movement_syncs(self):
        ws1, hello1 = await self.connect(1)
        ws2, hello2 = await self.connect(2)
        join = await self.recv_type(ws1, "join")          # первый видит второго
        self.assertEqual(join["uid"], 2)
        self.assertEqual(hello2["nearby"][0]["uid"], 1)   # второй видит первого

        await asyncio.sleep(0.3)                           # интервал, нужный серверу для скорости
        cx, cy = W.E_CATALOG["park"]["x"], W.E_CATALOG["park"]["y"]
        await ws2.send_json({"t": "move", "x": cx + 20.0, "y": cy})
        pos = await self.recv_type(ws1, "pos")              # первый получает движение второго
        self.assertEqual(pos["uid"], 2)

        await ws2.close()
        leave = await self.recv_type(ws1, "leave")          # присутствие второго исчезает
        self.assertEqual(leave["uid"], 2)
        await ws1.close()

    async def test_reconnect_restores_position(self):
        ws1, _ = await self.connect(1)
        await asyncio.sleep(0.3)
        cx, cy = W.E_CATALOG["park"]["x"], W.E_CATALOG["park"]["y"]
        await ws1.send_json({"t": "move", "x": cx + 20.0, "y": cy})
        await self.recv_type(ws1, "me")
        await ws1.close()
        await asyncio.sleep(0.2)
        ws1b, hello = await self.connect(1)
        self.assertAlmostEqual(hello["x"], cx + 20.0, delta=1.0)
        await ws1b.close()

    # --- валидация ---

    async def test_invalid_coordinates_rejected_with_authoritative_position(self):
        ws1, hello = await self.connect(1)
        await ws1.send_json({"t": "move", "x": "bad", "y": 1})
        err = await self.recv_type(ws1, "error")
        self.assertTrue(err["msg"])
        me = await self.recv_type(ws1, "me")
        self.assertEqual((me["x"], me["y"]), (hello["x"], hello["y"]))
        await ws1.close()

    async def test_speed_is_enforced_by_server(self):
        ws1, hello = await self.connect(1)
        await asyncio.sleep(0.3)
        await ws1.send_json({"t": "move", "x": hello["x"] + 600.0, "y": hello["y"]})
        me = await self.recv_type(ws1, "me")
        self.assertLess(me["x"] - hello["x"], 600.0)   # сервер не принял телепорт
        await ws1.close()

    async def test_flood_is_limited(self):
        ws1, _ = await self.connect(1)
        for _ in range(40):
            await ws1.send_json({"t": "ping"})
        saw_limit = False
        for _ in range(60):
            try:
                m = await ws1.receive_json(timeout=0.5)
            except asyncio.TimeoutError:
                break
            if m.get("msg") == "Слишком много сообщений.":
                saw_limit = True
                break
        self.assertTrue(saw_limit)
        await ws1.close()

    # --- сохранение позиции и перезапуск ---

    async def test_position_saved_on_disconnect_and_restored_after_restart(self):
        ws1, hello = await self.connect(1)
        await asyncio.sleep(0.3)
        cx, cy = W.E_CATALOG["park"]["x"], W.E_CATALOG["park"]["y"]
        await ws1.send_json({"t": "move", "x": cx + 20.0, "y": cy})
        await self.recv_type(ws1, "me")
        await ws1.close()
        await asyncio.sleep(0.3)
        import kumar_world_store as KWS
        self.assertIsNotNone(await KWS.load_position(self.primary, 1))   # позиция в kumar_kv
        self.save_mock.assert_not_awaited()                              # полного сохранения не было
        await self._restart()                                  # имитация перезапуска процесса
        ws1b, hello2 = await self.connect(1)
        self.assertAlmostEqual(hello2["x"], cx + 20.0, delta=1.0)
        await ws1b.close()

    # --- профессии через интерфейс ---

    async def test_jobs_visible_in_world_snapshot_and_rejected_claim_is_clean(self):
        headers = {"Authorization": "tma " + make_init(1, "Тест")}
        async with self.session.get(self.server.make_url("/api/world"), headers=headers) as r:
            body = await r.json()
        self.assertTrue(body["ok"])
        tasks = body["world"]["jobs"]["tasks"]
        self.assertEqual(len(tasks), 3)
        self.assertTrue(all(t["reward"] in (200, 500, 1000) for t in tasks))
        async with self.session.post(self.server.make_url("/api/world"), headers=headers,
                                     json={"action": "claim_job", "task": tasks[0]["id"],
                                           "tx_id": "int-1"}) as r:
            self.assertEqual(r.status, 400)                    # задание не выполнено
            body = await r.json()
            self.assertIn("не выполнено", body["msg"])
        self.assertEqual(self.B.get_user_economy(1)["balance"], 5000)  # баланс не менялся


if __name__ == "__main__":
    unittest.main()
