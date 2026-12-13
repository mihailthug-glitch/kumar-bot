"""Regression checks for the low-memory FCM implementation."""
import ast
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parent


class LightweightFcmTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = (ROOT / "kumar_fcm.py").read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source)

    def test_firebase_admin_sdk_is_not_imported(self):
        imports = []
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                imports.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imports.append(node.module or "")
        self.assertFalse(any(name.startswith("firebase_admin") for name in imports))

    def test_uses_official_fcm_http_v1_endpoint(self):
        self.assertIn("https://fcm.googleapis.com/v1/projects/", self.source)
        self.assertIn("/messages:send", self.source)

    def test_service_account_credentials_are_scoped_for_fcm(self):
        self.assertIn("service_account.Credentials.from_service_account_info", self.source)
        self.assertIn("https://www.googleapis.com/auth/firebase.messaging", self.source)

    def test_all_existing_notification_entry_points_remain(self):
        expected = {
            "send_incoming_call",
            "send_missed_call",
            "send_message_notification",
            "send_app_update",
            "send_admin_audio",
            "send_app_announcement",
        }
        actual = {
            node.name for node in self.tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        self.assertTrue(expected.issubset(actual))

    def test_data_payload_values_are_stringified(self):
        self.assertIn('"build": str(int(build))', self.source)
        self.assertIn('"video": "true" if video else "false"', self.source)


if __name__ == "__main__":
    unittest.main()
