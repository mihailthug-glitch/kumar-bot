import sys
import unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import kumar_os_plans as plans
import kumar_os_core as core
import kumar_os_roles as roles
from kumar_os_admin import admin_update_permissions, admin_set_role
from kumar_os_analytics import collect_account_analytics
import asyncio
from datetime import datetime, timedelta, timezone

class DummyApp:
    def is_admin(self, uid): return True
    def is_owner(self, uid): return False

class KumarOS21Tests(unittest.TestCase):
    def test_chat_analytics_is_free_and_account_manager_stays_pro(self):
        self.assertEqual(plans.MODULES["chat_analytics"]["min_plan"], plans.PLAN_FREE)
        self.assertTrue(plans.can_use_module(plans.PLAN_FREE, "chat_analytics"))
        self.assertFalse(plans.can_use_module(plans.PLAN_FREE, "account_manager"))

    def test_free_defaults_keep_existing_memory_voice_and_media_enabled(self):
        econ = {"os_plan": "free", "os_modules": {}}
        core.ensure_os_fields(econ, 10100)
        self.assertTrue(core.check_module(econ, "ai_memory"))
        self.assertTrue(core.check_module(econ, "voice_studio"))
        self.assertTrue(core.check_module(econ, "media_studio"))
        self.assertFalse(core.check_module(econ, "chat_analytics"))
        self.assertEqual(plans.get_limits("free")["max_modules_on"], 4)

    def test_free_user_can_enable_chat_analytics(self):
        econ = {"os_plan": "free", "os_modules": {}}
        core.ensure_os_fields(econ, 10001)
        ok, message = core.set_module(econ, "chat_analytics", True, user_id=10001)
        self.assertTrue(ok, message)
        self.assertTrue(core.check_module(econ, "chat_analytics"))

    def test_free_user_cannot_enable_account_manager(self):
        econ = {"os_plan": "free", "os_modules": {}}
        core.ensure_os_fields(econ, 10002)
        ok, _ = core.set_module(econ, "account_manager", True, user_id=10002)
        self.assertFalse(ok)

    def test_owner_is_always_ultra(self):
        econ = {"os_plan": "free", "os_modules": {}}
        core.ensure_os_fields(econ, roles.OWNER_TELEGRAM_ID)
        self.assertEqual(core.get_plan(econ, roles.OWNER_TELEGRAM_ID), plans.PLAN_ULTRA)
        self.assertEqual(roles.resolve_os_role(roles.OWNER_TELEGRAM_ID, econ), roles.ROLE_OWNER)

    def test_non_owner_cannot_forge_owner_role(self):
        econ = {"role": "owner"}
        self.assertEqual(roles.resolve_os_role(222, econ), roles.ROLE_USER)

    def test_explicit_user_role_blocks_legacy_admin_fallback(self):
        econ = {"os_role": "user"}
        self.assertEqual(roles.resolve_os_role(333, econ, DummyApp()), roles.ROLE_USER)

    def test_admin_permissions_are_default_denied_for_sensitive_actions(self):
        econ = {"os_role": "admin"}
        self.assertTrue(roles.has_permission(444, econ, "users_view"))
        self.assertFalse(roles.has_permission(444, econ, "plans_manage"))
        self.assertFalse(roles.has_permission(444, econ, "notifications_send"))

    def test_owner_can_revoke_legacy_admin_without_re_elevation(self):
        class App:
            def __init__(self): self.data = {"8": {"role": "admin"}, "_global": {}}
            def get_user_economy(self, uid): return self.data.setdefault(str(uid), {})
            def get_global_data(self): return self.data.setdefault("_global", {})
            def is_admin(self, uid): return uid == 8
            def is_owner(self, uid): return False
        app = App()
        asyncio.run(admin_set_role(app, roles.OWNER_TELEGRAM_ID, 8, "user"))
        self.assertEqual(roles.resolve_os_role(8, app.get_user_economy(8), app), roles.ROLE_USER)

    def test_owner_can_edit_admin_permissions(self):
        class App:
            def __init__(self): self.data = {"7": {"os_role": "admin", "os_admin_perms": {}}}
            def get_user_economy(self, uid): return self.data.setdefault(str(uid), {})
            def get_global_data(self): return self.data.setdefault("_global", {})
        app = App()
        updated = admin_update_permissions(app, roles.OWNER_TELEGRAM_ID, 7, {"plans_manage": True})
        self.assertTrue(updated["plans_manage"])
        self.assertFalse(roles.has_permission(7, app.get_user_economy(7), "notifications_send"))

    def test_analytics_counts_without_reading_message_text(self):
        class Message:
            def __init__(self, out, date, media=False):
                self.out, self.date, self.sender_id, self.media = out, date, (1 if out else 2), (object() if media else None)
            @property
            def raw_text(self):
                raise AssertionError("Analytics must not read message text")
        class Entity:
            id = 99
            title = "Test chat"
        class Dialog:
            entity = Entity()
            name = "Test chat"
        class Client:
            async def get_me(self):
                return type("Me", (), {"id": 1})()
            async def get_dialogs(self, limit):
                return [Dialog()]
            def iter_messages(self, entity, limit):
                async def gen():
                    yield Message(True, datetime.now(timezone.utc) - timedelta(hours=1), True)
                    yield Message(False, datetime.now(timezone.utc) - timedelta(hours=2))
                return gen()
        class Manager:
            clients = {555: Client()}
        data = asyncio.run(collect_account_analytics(Manager(), 555, 7))
        self.assertEqual(data["total"], 2)
        self.assertEqual(data["incoming"], 1)
        self.assertEqual(data["outgoing"], 1)
        self.assertEqual(data["media"], 1)

if __name__ == "__main__":
    unittest.main()
