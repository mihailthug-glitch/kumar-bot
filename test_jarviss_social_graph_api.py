import asyncio
import unittest

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

import jarviss_auth
import jarviss_messenger_api


class FakeB:
    def __init__(self):
        self.g = {"economy": {}, "admins": []}

    def get_global_data(self):
        return self.g

    def get_user_economy(self, uid, name=None):
        return self.g["economy"].setdefault(str(int(uid)), {
            "balance": 0, "authority": 0, "items": [], "privacy": {},
        })

    def is_admin(self, uid):
        return int(uid) in self.g["admins"]

    def now_local(self):
        import datetime
        return datetime.datetime.now(datetime.timezone.utc)

    async def save_memory_to_storage(self, force=False, reason=None):
        return None


class SocialGraphApiTests(unittest.TestCase):
    def test_friend_request_accept_remove_and_block(self):
        async def run():
            backend = FakeB()
            backend.get_user_economy(1)
            backend.get_user_economy(2)
            tokens = {"Bearer one": 1, "Bearer two": 2}

            async def auth(request):
                return tokens.get(request.headers.get("Authorization", ""))

            old = jarviss_auth.authenticate_request
            jarviss_auth.authenticate_request = auth
            try:
                app = web.Application()
                jarviss_messenger_api.register(app, backend)
                async with TestClient(TestServer(app)) as client:
                    h1, h2 = {"Authorization": "Bearer one"}, {"Authorization": "Bearer two"}
                    r = await client.post("/jarvis/messenger", json={
                        "action": "friend_request", "target": 2,
                    }, headers=h1)
                    self.assertEqual(r.status, 200)
                    self.assertTrue((await r.json())["ok"])

                    r = await client.post("/jarvis/messenger", json={
                        "view": True, "section": "relation", "target": 1,
                    }, headers=h2)
                    relation = (await r.json())["relation"]
                    self.assertTrue(relation["pending_in"])
                    request_id = relation["request_id"]

                    r = await client.post("/jarvis/messenger", json={
                        "action": "friend_accept", "target": 1, "request_id": request_id,
                    }, headers=h2)
                    self.assertTrue((await r.json())["ok"])

                    r = await client.post("/jarvis/messenger", json={
                        "view": True, "section": "relation", "target": 2,
                    }, headers=h1)
                    self.assertTrue((await r.json())["relation"]["friends"])

                    r = await client.post("/jarvis/messenger", json={
                        "action": "friend_remove", "target": 2,
                    }, headers=h1)
                    self.assertTrue((await r.json())["ok"])

                    r = await client.post("/jarvis/messenger", json={
                        "action": "block", "target": 2,
                    }, headers=h1)
                    self.assertTrue((await r.json())["ok"])

                    r = await client.post("/jarvis/messenger", json={
                        "view": True, "section": "relation", "target": 2,
                    }, headers=h1)
                    relation = (await r.json())["relation"]
                    self.assertTrue(relation["blocked_by_me"])
                    self.assertFalse(relation["friends"])
            finally:
                jarviss_auth.authenticate_request = old
        asyncio.run(run())


    def test_christmas_tree_allows_one_ornament_per_user_and_slot(self):
        async def run():
            backend = FakeB()
            backend.get_user_economy(1)
            backend.get_user_economy(2)
            tokens = {"Bearer one": 1, "Bearer two": 2}

            async def auth(request):
                return tokens.get(request.headers.get("Authorization", ""))

            old = jarviss_auth.authenticate_request
            jarviss_auth.authenticate_request = auth
            try:
                app = web.Application()
                jarviss_messenger_api.register(app, backend)
                async with TestClient(TestServer(app)) as client:
                    h1, h2 = {"Authorization": "Bearer one"}, {"Authorization": "Bearer two"}
                    first = await client.post("/jarvis/messenger", json={
                        "action": "christmas_tree_plant", "slot": 1,
                    }, headers=h1)
                    self.assertEqual(first.status, 200)
                    self.assertTrue((await first.json())["ok"])

                    duplicate_user = await client.post("/jarvis/messenger", json={
                        "action": "christmas_tree_plant", "slot": 2,
                    }, headers=h1)
                    self.assertEqual(duplicate_user.status, 409)

                    occupied_slot = await client.post("/jarvis/messenger", json={
                        "action": "christmas_tree_plant", "slot": 1,
                    }, headers=h2)
                    self.assertEqual(occupied_slot.status, 409)

                    second = await client.post("/jarvis/messenger", json={
                        "action": "christmas_tree_plant", "slot": 2,
                    }, headers=h2)
                    self.assertEqual(second.status, 200)
                    self.assertTrue((await second.json())["ok"])

                    view = await client.post("/jarvis/messenger", json={
                        "view": True, "section": "christmas_tree",
                    }, headers=h1)
                    data = await view.json()
                    self.assertEqual(data["mine_slot"], 1)
                    self.assertEqual([x["slot"] for x in data["ornaments"]], [1, 2])
            finally:
                jarviss_auth.authenticate_request = old
        asyncio.run(run())


    def test_admin_push_announcement_requires_session_and_sends_registered_devices(self):
        async def run():
            import kumar_fcm
            import os
            backend = FakeB()
            backend.get_user_economy(77)["fcm_tokens"] = ["device-token-1", "device-token-2"]
            import jarviss_updates
            old_auth = jarviss_auth.authenticate_request
            old_send = kumar_fcm.send_app_announcement
            old_latest = jarviss_updates._latest_build
            old_password = os.environ.get("JARVISS_ADMIN_PASSWORD")
            calls = []
            async def auth(request):
                return 77
            async def fake_latest():
                return (
                    1708,
                    "https://github.com/mihailthug-glitch/Jarviss/releases/download/build-signed-1708/Jarviss.apk",
                    "https://github.com/mihailthug-glitch/Jarviss/releases/tag/build-signed-1708",
                )
            def fake_send(tokens, **kwargs):
                calls.append((list(tokens), kwargs))
                return len(tokens)
            jarviss_auth.authenticate_request = auth
            jarviss_updates._latest_build = fake_latest
            kumar_fcm.send_app_announcement = fake_send
            os.environ["JARVISS_ADMIN_PASSWORD"] = "123456"
            try:
                app = web.Application()
                jarviss_messenger_api.register(app, backend)
                async with TestClient(TestServer(app)) as client:
                    headers = {"Authorization": "Bearer admin-test"}
                    login = await client.post("/jarvis/messenger", json={
                        "action": "admin_login", "password": "123456",
                    }, headers=headers)
                    self.assertEqual(login.status, 200)
                    admin_token = (await login.json())["admin_token"]
                    response = await client.post("/jarvis/messenger", json={
                        "action": "admin_send_push_announcement", "admin_token": admin_token,
                    }, headers=headers)
                    self.assertEqual(response.status, 200)
                    result = await response.json()
                    self.assertEqual(result["sent"], 2)
                    self.assertEqual(len(calls), 1)
                    self.assertEqual(calls[0][0], ["device-token-1", "device-token-2"])
                    self.assertEqual(calls[0][1]["build"], 1708)
                    self.assertEqual(calls[0][1]["title"], "Вышло обновление Kumar")
                    self.assertEqual(calls[0][1]["body"], "Доступна актуальная версия build 1708. Нажми, чтобы скачать APK.")
                    self.assertEqual(
                        calls[0][1]["apk_url"],
                        "https://github.com/mihailthug-glitch/Jarviss/releases/download/build-signed-1708/Jarviss.apk",
                    )
                    self.assertTrue(calls[0][1]["campaign_id"].startswith("admin-build-1708-"))
            finally:
                jarviss_auth.authenticate_request = old_auth
                kumar_fcm.send_app_announcement = old_send
                jarviss_updates._latest_build = old_latest
                if old_password is None:
                    os.environ.pop("JARVISS_ADMIN_PASSWORD", None)
                else:
                    os.environ["JARVISS_ADMIN_PASSWORD"] = old_password
        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
