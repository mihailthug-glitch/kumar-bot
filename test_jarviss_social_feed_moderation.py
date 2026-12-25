from __future__ import annotations

import unittest

from jarviss_social_feed import can_delete_post


class FakeBot:
    def __init__(self, linked=None, admins=None, roles=None):
        self.linked = linked or {}
        self.admins = set(admins or ())
        self.roles = roles or {}

    def get_global_data(self):
        return {"market": {"links": self.linked}}

    def is_admin(self, uid):
        return uid in self.admins

    def is_owner(self, uid):
        return False

    def get_user_economy(self, uid):
        return self.roles.get(uid, {})


class FeedPostDeletionPermissionTests(unittest.TestCase):
    def test_user_can_delete_own_post(self):
        self.assertTrue(can_delete_post(FakeBot(), 100, 100))

    def test_user_cannot_delete_another_users_post(self):
        self.assertFalse(can_delete_post(FakeBot(), 100, 200))

    def test_linked_telegram_admin_can_delete_any_post(self):
        bot = FakeBot(linked={"-7": 70}, admins={70})
        self.assertTrue(can_delete_post(bot, -7, 200))

    def test_admin_granted_in_kumar_os_panel_can_delete_any_post(self):
        bot = FakeBot(linked={"-7": 70}, roles={70: {"os_role": "admin"}})
        self.assertTrue(can_delete_post(bot, -7, 200))


if __name__ == "__main__":
    unittest.main()
