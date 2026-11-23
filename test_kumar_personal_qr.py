import asyncio
import os
import types
import unittest

import kumar_personal_qr as QR
import kumar_os_personal as OSP
import kumar_welcome as W


class PwdNeeded(Exception):
    pass


class FakeQR:
    def __init__(self, behaviour):
        self.url = "tg://login?token=abc"
        self.behaviour = behaviour          # 'timeout' | 'ok' | 'pwd'
        self.recreated = 0

    async def wait(self, timeout=None):
        if self.behaviour == "timeout":
            await asyncio.sleep(3600)       # wait_for обрежет через 2 с
        if self.behaviour == "pwd":
            raise PwdNeeded()
        return None

    async def recreate(self):
        self.recreated += 1
        self.url = f"tg://login?token=new{self.recreated}"


class FakeClient:
    def __init__(self, me_id, behaviour, right_password="pw"):
        self.me_id = me_id
        self.qr = FakeQR(behaviour)
        self.right_password = right_password
        self.session = types.SimpleNamespace(save=lambda: "SESSION-STRING")
        self.disconnected = False
        self.logged_out = False

    async def connect(self):
        return None

    async def qr_login(self):
        return self.qr

    async def get_me(self):
        return types.SimpleNamespace(id=self.me_id)

    async def sign_in(self, password=None):
        if password != self.right_password:
            raise ValueError("bad password")

    async def disconnect(self):
        self.disconnected = True

    async def log_out(self):
        self.logged_out = True


def factory_for(client):
    async def make(api_id, api_hash):
        return client
    return make


def seal(v):
    return "sealed:" + v


class QrFlowTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        QR._PENDING.clear()
        self._old = {k: os.environ.get(k) for k in ("KUMAR_TG_API_ID", "KUMAR_TG_API_HASH")}
        os.environ["KUMAR_TG_API_ID"] = "12345"
        os.environ["KUMAR_TG_API_HASH"] = "hash"
        self._old_pwd = QR._default_password_error
        QR._default_password_error = lambda: PwdNeeded

    def tearDown(self):
        QR._default_password_error = self._old_pwd
        for k, v in self._old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    async def test_no_credentials_means_clear_error(self):
        del os.environ["KUMAR_TG_API_ID"]
        self.assertFalse(QR.has_credentials())
        with self.assertRaises(QR.QrError):
            await QR.start(7)

    async def test_start_returns_link_and_keeps_pending(self):
        c = FakeClient(7, "timeout")
        res = await QR.start(7, factory=factory_for(c))
        self.assertEqual(res["state"], "waiting")
        self.assertTrue(res["url"].startswith("tg://login"))
        self.assertTrue(QR.pending(7))

    async def test_poll_waiting_then_refreshes_link(self):
        c = FakeClient(7, "timeout")
        await QR.start(7, factory=factory_for(c), now=1000)
        res = await QR.poll(7, now=1000 + QR.REFRESH_EVERY + 5)
        self.assertEqual(res["state"], "waiting")
        self.assertEqual(c.qr.recreated, 1)

    async def test_confirmed_login_saves_encrypted_session(self):
        c = FakeClient(7, "ok")
        await QR.start(7, factory=factory_for(c), now=1000)
        self.assertEqual((await QR.poll(7, now=1001))["state"], "confirmed")
        records = {}
        res = await QR.finish(7, records=records, seal=seal)
        self.assertEqual(res["state"], "saved")
        self.assertEqual(records["7"]["session_enc"], "sealed:SESSION-STRING")
        self.assertEqual(records["7"]["api_id_enc"], "sealed:12345")
        self.assertFalse(QR.pending(7))
        self.assertTrue(c.disconnected)

    async def test_2fa_password_path(self):
        c = FakeClient(7, "pwd", right_password="secret")
        await QR.start(7, factory=factory_for(c))
        self.assertEqual((await QR.poll(7))["state"], "need_password")
        with self.assertRaises(QR.QrError):
            await QR.password(7, "wrong")
        self.assertEqual((await QR.password(7, "secret"))["state"], "confirmed")

    async def test_password_not_needed_is_refused(self):
        c = FakeClient(7, "ok")
        await QR.start(7, factory=factory_for(c), now=1000)
        with self.assertRaises(QR.QrError):
            await QR.password(7, "x")

    async def test_wrong_account_is_rejected_and_not_saved(self):
        c = FakeClient(999, "ok")                 # вошли не тем аккаунтом
        await QR.start(7, factory=factory_for(c), now=1000)
        await QR.poll(7, now=1001)
        records = {}
        with self.assertRaises(QR.QrError):
            await QR.finish(7, records=records, seal=seal)
        self.assertEqual(records, {})
        self.assertTrue(c.logged_out)
        self.assertFalse(QR.pending(7))

    async def test_link_expires_after_five_minutes(self):
        c = FakeClient(7, "timeout")
        await QR.start(7, factory=factory_for(c), now=1000)
        res = await QR.poll(7, now=1000 + QR.PENDING_TTL + 1)
        self.assertEqual(res["state"], "expired")
        self.assertFalse(QR.pending(7))

    async def test_cancel_clears_pending(self):
        c = FakeClient(7, "timeout")
        await QR.start(7, factory=factory_for(c), now=1000)
        await QR.cancel(7)
        self.assertFalse(QR.pending(7))
        self.assertEqual((await QR.poll(7))["state"], "none")

    async def test_restart_replaces_previous_attempt(self):
        first = FakeClient(7, "timeout")
        await QR.start(7, factory=factory_for(first), now=1000)
        await QR.start(7, factory=factory_for(FakeClient(7, "timeout")), now=1001)
        self.assertTrue(first.disconnected)


class FakeMgr:
    def __init__(self):
        self.recs = {}
        self.started = []

    def _records(self):
        return self.recs

    def _seal(self, v):
        return seal(v)

    async def _start_account(self, uid):
        self.started.append(uid)
        return True, "Личный режим запущен."


class FakeBot:
    def __init__(self):
        self.sent = []

    async def send_message(self, chat_id, text):
        self.sent.append((chat_id, text))


class OsWrapperTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        QR._PENDING.clear()
        os.environ["KUMAR_TG_API_ID"] = "12345"
        os.environ["KUMAR_TG_API_HASH"] = "hash"
        self.mgr = FakeMgr()
        self.B = types.SimpleNamespace(ACCOUNT_AI=self.mgr, bot=FakeBot(), saves=[])
        self._old_factory = QR._default_factory
        self._old_pwd = QR._default_password_error
        QR._default_password_error = lambda: PwdNeeded

        async def save(**kw):
            self.B.saves.append(kw)
        self.B.save_memory_to_storage = save

    def tearDown(self):
        QR._default_factory = self._old_factory
        QR._default_password_error = self._old_pwd
        os.environ.pop("KUMAR_TG_API_ID", None)
        os.environ.pop("KUMAR_TG_API_HASH", None)

    async def test_full_flow_sends_link_in_private_and_starts_account(self):
        client = FakeClient(7, "ok")
        QR._default_factory = factory_for(client)
        res = await OSP.qr_start(self.B, 7)
        self.assertEqual(res["state"], "waiting")
        self.assertEqual(self.B.bot.sent[0][0], 7)
        self.assertIn("tg://login", self.B.bot.sent[0][1])      # ссылка уходит только в личку
        done = await OSP.qr_poll(self.B, 7)
        self.assertEqual(done["state"], "done")
        self.assertEqual(self.mgr.started, [7])
        self.assertIn("7", self.mgr.recs)
        self.assertTrue(self.B.saves)

    async def test_already_linked_account_cannot_start_again(self):
        self.mgr.recs["7"] = {"session_enc": "x"}
        with self.assertRaises(ValueError):
            await OSP.qr_start(self.B, 7)


class WelcomeMatchesFlowTests(unittest.TestCase):
    def test_welcome_points_to_connect_button(self):
        t = W.welcome_text(miniapp_on=True)
        self.assertIn("Подключить аккаунт", t)
        self.assertIn("в личку", t)


if __name__ == "__main__":
    unittest.main()
