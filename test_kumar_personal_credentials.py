import os
import unittest

from cryptography.fernet import Fernet

import kumar_personal_qr as QR
import kumar_os_personal as OSP
from kumar_os_roles import OWNER_TELEGRAM_ID

KEY_VAR = "USER_SESSION_ENCRYPTION_KEY"
ALL_VARS = [name for pair in QR.CREDENTIAL_PAIRS for name in pair] + [KEY_VAR]


class FakeMgr:
    def __init__(self):
        self.recs = {}
        self.clients = {}

    def _records(self):
        return self.recs

    def _mask_phone(self, phone):
        return phone

    def _open(self, value):
        return value


class FakeB:
    def __init__(self):
        self.ACCOUNT_AI = FakeMgr()


class CleanEnv(unittest.TestCase):
    def setUp(self):
        self._old = {k: os.environ.get(k) for k in ALL_VARS}
        for k in ALL_VARS:
            os.environ.pop(k, None)

    def tearDown(self):
        for k, v in self._old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    @staticmethod
    def set_key():
        os.environ[KEY_VAR] = Fernet.generate_key().decode()


class CredentialTests(CleanEnv):
    def test_nothing_set_means_not_configured_and_names_every_missing_variable(self):
        self.assertFalse(QR.has_credentials())
        self.assertFalse(QR.can_connect())
        self.assertEqual(QR.missing_credentials(), ["KUMAR_TG_API_ID", "KUMAR_TG_API_HASH", KEY_VAR])
        with self.assertRaises(QR.QrError) as ctx:
            QR.api_credentials()
        self.assertIn("не настроено администратором", str(ctx.exception))

    def test_main_pair(self):
        self.set_key()
        os.environ["KUMAR_TG_API_ID"] = "12345"
        os.environ["KUMAR_TG_API_HASH"] = "abc"
        self.assertEqual(QR.api_credentials(), (12345, "abc"))
        self.assertTrue(QR.can_connect())
        self.assertEqual(QR.missing_credentials(), [])

    def test_quotes_and_spaces_around_values_are_ignored(self):
        os.environ["KUMAR_TG_API_ID"] = ' "12345" '
        os.environ["KUMAR_TG_API_HASH"] = "'abc'"
        self.assertEqual(QR.api_credentials(), (12345, "abc"))

    def test_fallback_names_work_when_main_pair_is_missing(self):
        os.environ["TELEGRAM_API_ID"] = "777"
        os.environ["TELEGRAM_API_HASH"] = "tg-hash"
        self.assertEqual(QR.api_credentials(), (777, "tg-hash"))

    def test_owner_local_session_pair_is_used_as_last_resort(self):
        os.environ["KUMAR_LOCAL_API_ID"] = "555"
        os.environ["KUMAR_LOCAL_API_HASH"] = "local-hash"
        self.assertTrue(QR.has_credentials())
        self.assertEqual(QR.api_credentials(), (555, "local-hash"))

    def test_main_pair_wins_over_fallbacks(self):
        os.environ["TELEGRAM_API_ID"] = "777"
        os.environ["TELEGRAM_API_HASH"] = "tg-hash"
        os.environ["KUMAR_TG_API_ID"] = "12345"
        os.environ["KUMAR_TG_API_HASH"] = "abc"
        self.assertEqual(QR.api_credentials(), (12345, "abc"))

    def test_id_and_hash_are_never_mixed_between_different_apps(self):
        self.set_key()
        os.environ["KUMAR_TG_API_ID"] = "12345"          # хэша основной пары нет
        os.environ["TELEGRAM_API_HASH"] = "other-app-hash"
        self.assertFalse(QR.has_credentials())
        self.assertEqual(QR.missing_credentials(), ["KUMAR_TG_API_HASH"])

    def test_non_numeric_id_is_rejected_and_reported(self):
        self.set_key()
        os.environ["KUMAR_TG_API_ID"] = "abc"
        os.environ["KUMAR_TG_API_HASH"] = "hash"
        self.assertFalse(QR.has_credentials())
        self.assertEqual(QR.missing_credentials(), ["KUMAR_TG_API_ID"])

    def test_encryption_key_must_exist_and_be_a_valid_fernet_key(self):
        os.environ["KUMAR_TG_API_ID"] = "12345"
        os.environ["KUMAR_TG_API_HASH"] = "abc"
        self.assertFalse(QR.can_connect())                # ключа нет: вход дошёл бы до конца и упал на сохранении
        self.assertEqual(QR.missing_credentials(), [KEY_VAR])
        os.environ[KEY_VAR] = "not-a-fernet-key"
        self.assertFalse(QR.has_encryption_key())
        self.assertFalse(QR.can_connect())
        self.set_key()
        self.assertTrue(QR.has_encryption_key())
        self.assertTrue(QR.can_connect())


class StatusDiagnosticsTests(CleanEnv):
    def test_owner_sees_which_variables_are_missing(self):
        st = OSP.status(FakeB(), OWNER_TELEGRAM_ID)
        self.assertFalse(st["can_qr"])
        self.assertTrue(st["is_owner"])
        self.assertEqual(st["qr_missing"], ["KUMAR_TG_API_ID", "KUMAR_TG_API_HASH", KEY_VAR])

    def test_regular_player_gets_no_server_details(self):
        st = OSP.status(FakeB(), 12345)
        self.assertFalse(st["can_qr"])
        self.assertFalse(st["is_owner"])
        self.assertEqual(st["qr_missing"], [])

    def test_connect_form_stays_hidden_until_keys_and_encryption_are_both_ready(self):
        os.environ["KUMAR_TG_API_ID"] = "12345"
        os.environ["KUMAR_TG_API_HASH"] = "abc"
        self.assertFalse(OSP.status(FakeB(), OWNER_TELEGRAM_ID)["can_qr"])
        self.set_key()
        st = OSP.status(FakeB(), OWNER_TELEGRAM_ID)
        self.assertTrue(st["can_qr"])
        self.assertEqual(st["qr_missing"], [])

    def test_status_lists_only_active_autoresponder_chats(self):
        b = FakeB()
        b.ACCOUNT_AI.recs["9"] = {"autoresponder": {
            "-1": {"active": True, "title": "Друзья", "count": 3},
            "-2": {"active": False, "title": "Выключен", "count": 1},
        }}
        st = OSP.status(b, 9)
        self.assertEqual(st["autoreply"], [{"title": "Друзья", "count": 3}])
        self.assertIn("автоответчик", OSP.BUILTIN)


if __name__ == "__main__":
    unittest.main()
