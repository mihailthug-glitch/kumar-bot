"""Kumar World: обмен между игроками и админ-инструменты мира."""
import unittest
from unittest import mock

import kumar_evolution as E
import kumar_world as KW
import kumar_world_trade as KWT
from kumar_admin_hub import AdminError

NOW = 1_000_000.0


def setup_world():
    root = {}
    st = E.ensure_state(root, NOW)
    st["treasury"] = 555
    KW.grant_item(root, 1, "kw_key", 2)            # продавец
    buyer = {"balance": 1000}
    seller = {"balance": 50}
    return root, st, buyer, seller


class TradeTests(unittest.TestCase):
    def test_trade_moves_item_pays_seller_minus_fee_and_fee_to_treasury(self):
        root, st, buyer, seller = setup_world()
        r = KWT.trade_item(root, buyer, seller, 2, 1, "kw_key", 300, "t1", NOW, st)
        fee = 300 * KWT.TRADE_FEE_PERCENT // 100
        self.assertEqual(r["fee"], fee)
        self.assertEqual(buyer["balance"], 700)
        self.assertEqual(seller["balance"], 50 + 300 - fee)
        self.assertEqual(st["treasury"], 555 + fee)
        self.assertEqual(root["kumar_world"]["inventory"]["1"], {"kw_key": 1})
        self.assertEqual(root["kumar_world"]["inventory"]["2"], {"kw_key": 1})

    def test_insufficient_balance_changes_nothing(self):
        root, st, buyer, seller = setup_world()
        buyer["balance"] = 10
        with self.assertRaises(KWT.TradeError):
            KWT.trade_item(root, buyer, seller, 2, 1, "kw_key", 300, "t2", NOW)
        self.assertEqual(seller["balance"], 50)
        self.assertEqual(root["kumar_world"]["inventory"]["1"], {"kw_key": 2})
        self.assertNotIn("2", root["kumar_world"]["inventory"])

    def test_seller_must_own_item(self):
        root, st, buyer, seller = setup_world()
        with self.assertRaisesRegex(KWT.TradeError, "нет этого предмета"):
            KWT.trade_item(root, buyer, seller, 2, 1, "kw_bike", 300, "t3", NOW)
        self.assertEqual(buyer["balance"], 1000)

    def test_cannot_buy_from_self(self):
        root, st, buyer, seller = setup_world()
        with self.assertRaisesRegex(KWT.TradeError, "самого себя"):
            KWT.trade_item(root, buyer, buyer, 1, 1, "kw_key", 300, "t4", NOW)

    def test_buyer_inventory_capacity_checked_before_charge(self):
        root, st, buyer, seller = setup_world()
        bag = root["kumar_world"]["inventory"].setdefault("2", {})
        for i in range(KW.MAX_SLOTS):
            bag[f"kw_x_{i}"] = 1
        with self.assertRaisesRegex(KWT.TradeError, "полон"):
            KWT.trade_item(root, buyer, seller, 2, 1, "kw_key", 300, "t5", NOW)
        self.assertEqual(buyer["balance"], 1000)

    def test_price_bounds(self):
        root, st, buyer, seller = setup_world()
        for bad in (0, -5, KWT.MAX_PRICE + 1, "100", True):
            with self.subTest(price=bad), self.assertRaises(KWT.TradeError):
                KWT.trade_item(root, buyer, seller, 2, 1, "kw_key", bad, f"p-{bad}", NOW)

    def test_repeated_transaction_is_not_executed_twice(self):
        root, st, buyer, seller = setup_world()
        KWT.trade_item(root, buyer, seller, 2, 1, "kw_key", 300, "same", NOW)
        self.assertEqual(KWT.trade_item(root, buyer, seller, 2, 1, "kw_key", 300, "same", NOW),
                         {"duplicate": True})
        self.assertEqual(buyer["balance"], 700)


class FakeB:
    def __init__(self, admins=(), owners=()):
        self.admins, self.owners = set(admins), set(owners)
        self.root, self.econ, self.audit = {}, {}, []
        E.ensure_state(self.root, NOW)

    def is_admin(self, uid):
        return uid in self.admins or uid in self.owners

    def is_owner(self, uid):
        return uid in self.owners

    def get_user_economy(self, uid, name=None):
        return self.econ.setdefault(int(uid), {"balance": 0})

    def get_global_data(self):
        return self.root


class AdminTests(unittest.TestCase):
    def test_non_admin_cannot_read_report_or_grant(self):
        B = FakeB()
        with self.assertRaises(AdminError) as ctx:
            KWT.admin_report(B, 9, NOW)
        self.assertEqual(ctx.exception.status, 403)
        with self.assertRaises(AdminError):
            KWT.admin_grant_item(B, 9, 1, "kw_key", 1, "тест причины")

    def test_grant_requires_reason(self):
        B = FakeB(admins={5})
        with self.assertRaisesRegex(AdminError, "причину"):
            KWT.admin_grant_item(B, 5, 1, "kw_key", 1, "  ")
        self.assertEqual(B.root.get("kumar_world", {}).get("inventory", {}), {})

    def test_admin_grant_works_and_is_audited(self):
        B = FakeB(admins={5})
        with mock.patch("kumar_world_trade._log") as log:
            r = KWT.admin_grant_item(B, 5, 1, "kw_map", 2, "компенсация за баг")
        self.assertEqual(r["bag"], {"kw_map": 2})
        log.assert_called_once()
        self.assertEqual(log.call_args.args[2], "world_grant_item")

    def test_report_includes_suspicious_and_recent(self):
        B = FakeB(admins={5})
        rep = KWT.admin_report(B, 5, NOW)
        self.assertIn("suspicious", rep)
        self.assertIn("recent", rep)
        self.assertIn("by_kind", rep)


if __name__ == "__main__":
    unittest.main()
