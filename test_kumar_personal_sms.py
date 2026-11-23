import asyncio
import os
import types
import unittest

import kumar_personal_qr as QR
import kumar_personal_sms as SMS


class TwoFA(Exception):
    pass


class BadCode(Exception):
    pass


class BadPhone(Exception):
    pass


ERRS = {"flood": BadPhone, "expired": BadCode, "invalid": BadCode, "bad_phone": BadPhone, "twofa": TwoFA}


class FakeClient:
    def __init__(self, me_id=42, need_2fa=False, code="12345", pwd="pw"):
        self.me_id = me_id
        self.need_2fa = need_2fa
        self.code = code
        self.pwd = pwd
        self.sent_to = None
        self.session = types.SimpleNamespace(save=lambda: "SESSION-STRING")
        self.disconnected = False

    async def connect(self):
        return None

    async def send_code_request(self, phone):
        self.sent_to = phone
        return types.SimpleNamespace(phone_code_hash="HASH")

    async def sign_in(self, phone=None, code=None, phone_code_hash=None, password=None):
        if password is not None:
            if password != self.pwd:
                raise BadCode("wrong pwd")
            return None
        if code != self.code or phone_code_hash != "HASH":
            raise BadCode("bad code")
        if self.need_2fa:
            raise TwoFA()

    async def get_me(self):
        return types.SimpleNamespace(id=self.me_id)

    async def disconnect(self):
        self.disconnected = True

    async def log_out(self):
        pass


def factory_for(client):
    async def f(api_id, api_hash):
        return client
    return f


class SmsTests(unittest.TestCase):
    def setUp(self):
        os.environ["KUMAR_TG_API_ID"] = "12345"
        os.environ["KUMAR_TG_API_HASH"] = "abcdef"
        QR._PENDING.clear()

    def run_(self, coro):
        return asyncio.run(coro)

    def test_normalize_phone(self):
        self.assertEqual(SMS._normalize_phone("+7 999 123-45-67"), "+79991234567")
        self.assertEqual(SMS._normalize_phone("79991234567"), "+79991234567")
        with self.assertRaises(QR.QrError):
            SMS._normalize_phone("abc")

    def test_full_flow_no_2fa(self):
        c = FakeClient()
        r = self.run_(SMS.start(42, "+79991234567", factory=factory_for(c), now=1000, errors=ERRS))
        self.assertEqual(r["state"], "code")
        self.assertEqual(c.sent_to, "+79991234567")
        r = self.run_(SMS.code(42, "1 2-3 4 5", now=1001, errors=ERRS))
        self.assertEqual(r["state"], "confirmed")

    def test_wrong_code_keeps_session(self):
        c = FakeClient()
        self.run_(SMS.start(42, "+79991234567", factory=factory_for(c), now=1000, errors=ERRS))
        with self.assertRaises(QR.QrError):
            self.run_(SMS.code(42, "00000", now=1001, errors=ERRS))
        self.assertIn(42, QR._PENDING)

    def test_2fa_then_password(self):
        c = FakeClient(need_2fa=True)
        self.run_(SMS.start(42, "+79991234567", factory=factory_for(c), now=1000, errors=ERRS))
        r = self.run_(SMS.code(42, "12345", now=1001, errors=ERRS))
        self.assertEqual(r["state"], "need_password")
        with self.assertRaises(QR.QrError):
            self.run_(SMS.password(42, "wrong", now=1002))
        r = self.run_(SMS.password(42, "pw", now=1003))
        self.assertEqual(r["state"], "confirmed")

    def test_code_without_start_rejected(self):
        with self.assertRaises(QR.QrError):
            self.run_(SMS.code(7, "12345"))

    def test_expired_pending(self):
        c = FakeClient()
        self.run_(SMS.start(42, "+79991234567", factory=factory_for(c), now=1000, errors=ERRS))
        with self.assertRaises(QR.QrError):
            self.run_(SMS.code(42, "12345", now=1000 + QR.PENDING_TTL + 1, errors=ERRS))

    def test_finish_rejects_other_account(self):
        c = FakeClient(me_id=999)
        self.run_(SMS.start(42, "+79991234567", factory=factory_for(c), now=1000, errors=ERRS))
        self.run_(SMS.code(42, "12345", now=1001, errors=ERRS))
        records = {}
        with self.assertRaises(QR.QrError):
            self.run_(QR.finish(42, records=records, seal=lambda v: v))
        self.assertEqual(records, {})


if __name__ == "__main__":
    unittest.main()
