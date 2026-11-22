
"""Tests for Kumar OS 5.0 foundation modules (no network / no Telegram)."""
from __future__ import annotations

import time
import unittest
from types import SimpleNamespace


class FakeB:
    OWNER_TELEGRAM_ID = 1

    def __init__(self):
        self._g = {
            "economy": {},
            "donations": {"payments": [], "users": {}},
            "admins": [1],
            "inbox": {},
            "os_audit": [],
        }

    def get_global_data(self):
        return self._g

    def get_user_economy(self, uid, name=None):
        e = self._g["economy"].setdefault(str(int(uid)), {
            "nickname": name or f"User{uid}",
            "name": name or f"User{uid}",
            "balance": 1000,
            "authority": 100,
            "role": "owner" if int(uid) == 1 else "user",
            "status": "none",
            "created_ts": time.time(),
        })
        return e

    def is_owner(self, uid):
        return int(uid) == self.OWNER_TELEGRAM_ID

    def is_admin(self, uid):
        e = self.get_user_economy(uid)
        return e.get("role") in ("admin", "owner") or int(uid) in self._g.get("admins", [])

    def resolve_user_display_name(self, uid, with_prefix=False):
        e = self.get_user_economy(uid)
        return str(e.get("nickname") or e.get("name") or uid)

    def get_title(self, authority):
        return "Пацан" if authority < 500 else "Авторитет"

    def grant_admin(self, uid):
        if uid not in self._g["admins"]:
            self._g["admins"].append(uid)

    def notify_user(self, *a, **k):
        return True

    def now_local(self):
        from datetime import datetime, timezone
        return datetime.now(timezone.utc)


class IdentityTests(unittest.TestCase):
    def setUp(self):
        self.B = FakeB()
        self.B.get_user_economy(1, "Owner")
        self.B.get_user_economy(2, "Alice")
        self.B.get_user_economy(3, "Bob")
        self.B._g["economy"]["2"]["nickname"] = "Алиса"
        self.B._g["economy"]["3"]["privacy"] = {"profile_public": False}

    def test_public_user_role(self):
        from kumar_identity import public_user, effective_role
        self.assertEqual(effective_role(self.B, 1), "owner")
        card = public_user(self.B, 1, viewer_id=2)
        self.assertEqual(card["role"], "owner")
        self.assertFalse(card.get("hidden"))

    def test_hidden_profile(self):
        from kumar_identity import public_user
        card = public_user(self.B, 3, viewer_id=2)
        self.assertTrue(card.get("hidden"))
        card_self = public_user(self.B, 3, viewer_id=3, include_private=True)
        self.assertFalse(card_self.get("hidden"))

    def test_search(self):
        from kumar_identity import search_players
        found = search_players(self.B, "али", viewer_id=1)
        self.assertTrue(any(p["id"] == 2 for p in found))
        # hidden not for stranger
        found2 = search_players(self.B, "Bob", viewer_id=2)
        self.assertFalse(any(p["id"] == 3 and not p.get("hidden") for p in found2))

    def test_donor_tier_support_expiry(self):
        from kumar_identity import donor_tier_of, public_user
        self.B._g["donations"]["users"]["2"] = {"tier": 1, "support_until": time.time() - 10}
        # tier stored 1 but expired — public_user zeros visual
        card = public_user(self.B, 2, viewer_id=2)
        self.assertEqual(card["donor_tier"], 0)


class NotifyTests(unittest.TestCase):
    def setUp(self):
        self.B = FakeB()
        self.B.get_user_economy(10, "Player")

    def test_push_and_unread(self):
        from kumar_notify import push, unread_count, list_inbox, mark_read
        push(self.B, 10, kind="like", title="Test like", text="x", ref="p1")
        self.assertEqual(unread_count(self.B, 10), 1)
        # dedup
        push(self.B, 10, kind="like", title="Test like", text="x", ref="p1")
        self.assertEqual(unread_count(self.B, 10), 1)
        data = list_inbox(self.B, 10)
        self.assertEqual(data["unread"], 1)
        mark_read(self.B, 10, all_items=True)
        self.assertEqual(unread_count(self.B, 10), 0)

    def test_prefs_block(self):
        from kumar_notify import push, set_prefs, unread_count
        set_prefs(self.B, 10, {"social": False})
        push(self.B, 10, kind="like", title="Blocked", ref="z")
        self.assertEqual(unread_count(self.B, 10), 0)
        push(self.B, 10, kind="role", title="Admin", force=True)
        self.assertEqual(unread_count(self.B, 10), 1)


class AdminHubTests(unittest.TestCase):
    def setUp(self):
        self.B = FakeB()
        self.B.get_user_economy(1, "Owner")
        self.B.get_user_economy(5, "Target")
        self.B.get_user_economy(1)["role"] = "owner"

    def test_grant_resources_and_audit(self):
        from kumar_admin_hub import grant_resources, player_history, overview
        r = grant_resources(self.B, 1, 5, balance_delta=100, authority_delta=5, reason="test")
        self.assertEqual(r["balance"], 1100)
        hist = player_history(self.B, 1, 5)
        self.assertEqual(hist["balance"], 1100)
        ov = overview(self.B, 1)
        self.assertGreaterEqual(ov["players"], 2)

    def test_non_admin_forbidden(self):
        from kumar_admin_hub import overview, AdminError
        with self.assertRaises(AdminError):
            overview(self.B, 5)

    def test_donate_free_no_stars_payment(self):
        from kumar_admin_hub import grant_donate
        grant_donate(self.B, 1, 5, "support")
        payments = self.B.get_global_data()["donations"]["payments"]
        self.assertEqual(len(payments), 0)
        donor = self.B.get_global_data()["donations"]["users"]["5"]
        self.assertGreaterEqual(int(donor.get("tier", 0)), 1)
        self.assertGreaterEqual(int(donor.get("free_grants", 0)), 1)


if __name__ == "__main__":
    unittest.main()
