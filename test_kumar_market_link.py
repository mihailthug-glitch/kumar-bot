import unittest

from kumar_market_link import Linker, LinkError, TTL
from test_kumar_market import FakeB


class LinkTests(unittest.TestCase):
    def setUp(self):
        self.L = Linker(FakeB())

    def test_telegram_users_need_no_link_and_accounts_start_unlinked(self):
        self.assertEqual(self.L.linked_uid(42), 42)
        self.assertIsNone(self.L.linked_uid(-7))

    def test_full_flow_links_account_to_telegram(self):
        r = self.L.start(-7, "misha", now=100)
        self.assertRegex(r["code"], r"^[A-Z2-9]{4}-[A-Z2-9]{4}$")
        key, name = self.L.claim(555, r["code"].lower().replace("-", " "), now=110)
        self.assertEqual(name, "misha")
        self.assertIsNone(self.L.linked_uid(-7))   # без подтверждения доступа нет
        self.L.confirm(555, key, now=120)
        self.assertEqual(self.L.linked_uid(-7), 555)

    def test_code_is_single_use_and_expires(self):
        r = self.L.start(-7, "m", now=0)
        key, _ = self.L.claim(1, r["code"], now=1)
        self.L.confirm(1, key, now=2)
        with self.assertRaises(LinkError):
            self.L.claim(2, r["code"], now=3)
        r2 = self.L.start(-8, "n", now=10)
        with self.assertRaises(LinkError):
            self.L.claim(3, r2["code"], now=10 + TTL + 1)

    def test_only_claiming_user_can_confirm(self):
        r = self.L.start(-7, "m", now=0)
        key, _ = self.L.claim(1, r["code"], now=1)
        with self.assertRaises(LinkError):
            self.L.confirm(2, key, now=2)
        self.assertIsNone(self.L.linked_uid(-7))

    def test_reject_removes_request(self):
        r = self.L.start(-7, "m", now=0)
        key, _ = self.L.claim(1, r["code"], now=1)
        self.L.reject(1, key)
        with self.assertRaises(LinkError):
            self.L.confirm(1, key, now=2)

    def test_new_code_invalidates_previous_one(self):
        a = self.L.start(-7, "m", now=0)
        self.L.start(-7, "m", now=1)
        with self.assertRaises(LinkError):
            self.L.claim(1, a["code"], now=2)

    def test_bruteforce_is_throttled(self):
        self.L.start(-7, "m", now=0)
        for i in range(6):
            with self.assertRaises(LinkError):
                self.L.claim(9, f"AAAA-BBB{i}", now=1 + i)
        with self.assertRaises(LinkError) as cm:
            self.L.claim(9, "AAAA-BBBB", now=10)
        self.assertIn("Слишком много", str(cm.exception))

    def test_telegram_account_cannot_start_link(self):
        with self.assertRaises(LinkError):
            self.L.start(42, "x")


if __name__ == "__main__":
    unittest.main()
