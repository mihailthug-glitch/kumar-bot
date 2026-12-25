import asyncio
import unittest

import kumar_market as km
from kumar_market import Market, MarketError


class FakeB:
    def __init__(self):
        self.g = {"economy": {}, "admins": []}

    def get_global_data(self):
        return self.g

    def get_user_economy(self, uid, name=None):
        return self.g["economy"].setdefault(str(int(uid)), {"balance": 5500, "authority": 10, "items": []})

    def is_admin(self, uid):
        return int(uid) in self.g["admins"]


def bal(B, uid):
    return B.get_user_economy(uid)["balance"]


class MarketTests(unittest.TestCase):
    def setUp(self):
        self.B = FakeB()
        self.M = Market(self.B)
        self.B.get_user_economy(1)["balance"] = 10_000

    def test_wallet_real_balance_and_telegram_only(self):
        self.assertEqual(self.M.wallet(1)["balance"], 10_000)
        with self.assertRaises(MarketError) as cm:
            self.M.wallet(-5)
        self.assertEqual(cm.exception.code, "telegram_required")

    def test_successful_purchase_charges_server_price_and_grants(self):
        r = self.M.purchase(1, "co_rose", "op-aaaaaaaa1")
        self.assertTrue(r["ok"])
        self.assertEqual(bal(self.B, 1), 10_000 - 1800)
        inv = self.M.inventory(1)["items"]
        self.assertEqual([i["id"] for i in inv], ["co_rose"])
        h = self.M.history(1, "purchase")["items"]
        self.assertEqual(h[0]["amount"], -1800)
        self.assertEqual(h[0]["status"], "completed")

    def test_insufficient_napas(self):
        self.B.get_user_economy(1)["balance"] = 100
        with self.assertRaises(MarketError) as cm:
            self.M.purchase(1, "co_rose", "op-aaaaaaaa2")
        self.assertEqual((cm.exception.code, cm.exception.msg), ("insufficient", "Недостаточно Napas для покупки"))
        self.assertEqual(bal(self.B, 1), 100)
        self.assertEqual(self.M.inventory(1)["items"], [])

    def test_unique_item_cannot_be_bought_twice(self):
        self.M.purchase(1, "co_rose", "op-aaaaaaaa3")
        with self.assertRaises(MarketError) as cm:
            self.M.purchase(1, "co_rose", "op-aaaaaaaa4")
        self.assertEqual(cm.exception.code, "already_owned")
        self.assertEqual(bal(self.B, 1), 10_000 - 1800)

    def test_same_op_id_is_idempotent(self):
        a = self.M.purchase(1, "co_rose", "op-aaaaaaaa5")
        b = self.M.purchase(1, "co_rose", "op-aaaaaaaa5")
        self.assertTrue(b["replayed"])
        self.assertEqual(a["order"]["order_id"], b["order"]["order_id"])
        self.assertEqual(bal(self.B, 1), 10_000 - 1800)

    def test_op_id_reuse_for_other_item_rejected(self):
        self.M.purchase(1, "co_rose", "op-aaaaaaaa6")
        with self.assertRaises(MarketError) as cm:
            self.M.purchase(1, "co_cyan", "op-aaaaaaaa6")
        self.assertEqual(cm.exception.code, "op_conflict")

    def test_concurrent_requests_charge_once(self):
        async def run():
            async def buy(i):
                try:
                    await asyncio.sleep(0)
                    return self.M.purchase(1, "av_wolf", f"op-concurr{i:04d}")
                except MarketError as e:
                    return e.code
            return await asyncio.gather(*[buy(i) for i in range(20)])
        results = asyncio.run(run())
        self.assertEqual(sum(1 for r in results if isinstance(r, dict)), 1)
        self.assertEqual(bal(self.B, 1), 10_000 - 1500)

    def test_balance_never_negative_under_many_distinct_items(self):
        self.B.get_user_economy(1)["balance"] = 5000
        for i, item in enumerate(["co_rose", "co_cyan", "av_wolf", "fr_crimson", "bd_early"]):
            try:
                self.M.purchase(1, item, f"op-many-{i:04d}")
            except MarketError:
                pass
        self.assertGreaterEqual(bal(self.B, 1), 0)

    def test_grant_failure_refunds(self):
        orig = self.M._grant
        def boom(*a, **k):
            raise RuntimeError("db down")
        self.M._grant = boom
        with self.assertRaises(MarketError) as cm:
            self.M.purchase(1, "co_rose", "op-aaaaaaaa7")
        self.assertEqual(cm.exception.code, "grant_failed")
        self.assertEqual(bal(self.B, 1), 10_000)
        self.assertEqual(self.M.inventory(1)["items"], [])
        kinds = [h["kind"] for h in self.M.history(1)["items"]]
        self.assertIn("refund", kinds)
        self.M._grant = orig
        # после сбоя покупку можно повторить с новым op_id
        self.assertTrue(self.M.purchase(1, "co_rose", "op-aaaaaaaa8")["ok"])

    def test_replay_after_failed_grant_does_not_charge(self):
        self.M._grant = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x"))
        with self.assertRaises(MarketError):
            self.M.purchase(1, "co_rose", "op-aaaaaaaa9")
        r = self.M.purchase(1, "co_rose", "op-aaaaaaaa9")
        self.assertFalse(r["ok"])
        self.assertEqual(bal(self.B, 1), 10_000)

    def test_client_price_is_ignored_and_bad_op_rejected(self):
        with self.assertRaises(MarketError):
            self.M.purchase(1, "co_rose", "short")
        with self.assertRaises(MarketError) as cm:
            self.M.purchase(-3, "co_rose", "op-aaaaaaaa10")
        self.assertEqual(cm.exception.code, "telegram_required")

    def test_stock_limit(self):
        self.B.g["admins"].append(9)
        self.M.admin_upsert(9, {"id": "av_wolf", "stock": 1})
        self.B.get_user_economy(2)["balance"] = 5000
        self.M.purchase(1, "av_wolf", "op-stock-0001")
        with self.assertRaises(MarketError) as cm:
            self.M.purchase(2, "av_wolf", "op-stock-0002")
        self.assertEqual(cm.exception.code, "sold_out")

    def test_repeatable_item_allows_second_purchase(self):
        self.B.g["admins"].append(9)
        self.M.admin_upsert(9, {"id": "st_cool", "repeatable": True})
        self.M.purchase(1, "st_cool", "op-rep-00001")
        self.M.purchase(1, "st_cool", "op-rep-00002")
        self.assertEqual(self.M.inventory(1)["items"][0]["owned_count"], 2)

    def test_equip_unequip_and_public_style_persist_in_state(self):
        self.M.purchase(1, "bd_early", "op-equip-001")
        self.M.purchase(1, "co_rose", "op-equip-002")
        self.M.equip(1, "bd_early", True)
        self.M.equip(1, "co_rose", True)
        style = self.M.public_style(self.B.get_user_economy(1))
        self.assertEqual(style["badge"]["value"], "🚀")
        self.assertEqual(style["color"]["value"], "#fb7185")
        self.M.equip(1, "bd_early", False)
        self.assertNotIn("badge", self.M.public_style(self.B.get_user_economy(1)))
        with self.assertRaises(MarketError):
            self.M.equip(1, "av_dragon", True)  # не куплен

    def test_one_item_per_slot(self):
        self.M.purchase(1, "co_rose", "op-slot-0001")
        self.M.purchase(1, "co_cyan", "op-slot-0002")
        self.M.equip(1, "co_rose", True)
        self.M.equip(1, "co_cyan", True)
        inv = {i["id"]: i["active"] for i in self.M.inventory(1)["items"]}
        self.assertEqual(inv, {"co_rose": False, "co_cyan": True})

    def test_game_item_reaches_game_inventory(self):
        self.M.purchase(1, "gm_sneakers", "op-game-0001")
        self.assertIn("sneakers", self.B.get_user_economy(1)["items"])
        with self.assertRaises(MarketError):
            self.M.purchase(1, "gm_sneakers", "op-game-0002")

    def test_game_item_already_owned_in_game_is_blocked_without_charge(self):
        self.B.get_user_economy(1)["items"].append("lucky_chain")
        with self.assertRaises(MarketError):
            self.M.purchase(1, "gm_chain", "op-game-0003")
        self.assertEqual(bal(self.B, 1), 10_000)

    def test_admin_only_can_change_catalog_and_prices(self):
        with self.assertRaises(MarketError) as cm:
            self.M.admin_upsert(1, {"id": "co_rose", "price": 1})
        self.assertEqual(cm.exception.code, "forbidden")
        self.B.g["admins"].append(9)
        self.M.admin_upsert(9, {"id": "co_rose", "price": 500})
        self.M.purchase(1, "co_rose", "op-admin-0001")
        self.assertEqual(bal(self.B, 1), 9500)
        self.M.admin_upsert(9, {"id": "co_cyan", "enabled": False})
        with self.assertRaises(MarketError):
            self.M.purchase(1, "co_cyan", "op-admin-0002")
        self.assertNotIn("co_cyan", [i["id"] for i in self.M.catalog(1)["items"]])
        self.M.admin_upsert(9, {"id": "my_new", "category": "badges", "title": "Новый", "price": 10, "rarity": "epic"})
        self.assertIn("my_new", [i["id"] for i in self.M.catalog(1, "badges")["items"]])
        self.assertEqual(len(self.M.admin_orders(9)["orders"]), 1)
        with self.assertRaises(MarketError):
            self.M.admin_upsert(9, {"id": "bad", "price": 5})
        with self.assertRaises(MarketError):
            self.M.admin_upsert(9, {"id": "co_rose", "price": -5})

    def test_history_collapses_duplicate_ledger_rows_but_keeps_real_same_amount_credits(self):
        econ = self.B.get_user_economy(1)
        econ["ledger"] = [
            {"ts": 123.456, "money": 8232, "balance": 9232, "authority": 0, "reason": "Награда"},
            {"ts": 123.456, "money": 8232, "balance": 9232, "authority": 0, "reason": "Игровое действие"},
            {"ts": 123.456, "money": 8232, "balance": 17464, "authority": 0, "reason": "Другая награда"},
        ]
        rows = self.M.history(1, "topup")["items"]
        self.assertEqual(len(rows), 2)
        self.assertEqual([(r["amount"], r["balance_after"]) for r in rows],
                         [(8232, 17464), (8232, 9232)])

    def test_duplicate_fingerprint_does_not_hide_specific_transaction_filter(self):
        econ = self.B.get_user_economy(1)
        econ["ledger"] = [
            {"ts": 124.0, "money": -1800, "balance": 8200, "authority": 0, "reason": "Kumar Market: покупка #order-001"},
            {"ts": 124.0, "money": -1800, "balance": 8200, "authority": 0, "reason": "Игровое действие"},
        ]
        rows = self.M.history(1, "purchase")["items"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["kind"], "purchase")

    def test_history_filters(self):
        self.M.purchase(1, "co_rose", "op-hist-00001")
        e = self.B.get_user_economy(1)
        import kumar_tx
        kumar_tx.credit(e, 700, reason="Ежедневная награда", now=1.0)
        self.assertEqual(len(self.M.history(1, "purchase")["items"]), 1)
        self.assertEqual(len(self.M.history(1, "topup")["items"]), 1)
        self.assertEqual(len(self.M.history(1, "all")["items"]), 2)

    def test_catalog_has_all_ten_categories_with_items(self):
        cat = self.M.catalog(1)
        self.assertEqual(len(cat["categories"]), 10)
        have = {i["category"] for i in cat["items"]}
        self.assertEqual(have, {c["id"] for c in cat["categories"]})

    def test_owned_status_in_catalog(self):
        self.M.purchase(1, "co_rose", "op-cat-000001")
        row = [i for i in self.M.catalog(1)["items"] if i["id"] == "co_rose"][0]
        self.assertEqual((row["status"], row["owned"]), ("owned", True))

    def test_jarviss_profile_reads_market_style_from_linked_telegram_wallet(self):
        from kumar_identity import public_user
        from kumar_market_link import Linker

        app_uid, telegram_uid = -71, 71
        app_econ = self.B.get_user_economy(app_uid)
        telegram_econ = self.B.get_user_economy(telegram_uid)
        telegram_econ["balance"] = 100_000
        Linker(self.B)._st()["links"][str(app_uid)] = telegram_uid

        self.M.purchase(telegram_uid, "ef_flame", "op-linked-flame-01")
        self.M.purchase(telegram_uid, "fr_neon", "op-linked-frame-01")
        self.M.purchase(telegram_uid, "co_gold", "op-linked-color-01")
        self.M.equip(telegram_uid, "ef_flame", True)
        self.M.equip(telegram_uid, "fr_neon", True)
        self.M.equip(telegram_uid, "co_gold", True)

        profile = public_user(self.B, app_uid, viewer_id=app_uid, econ=app_econ)
        style = profile.get("market") or {}
        self.assertEqual(style.get("effect", {}).get("value"), "flame")
        self.assertEqual(style.get("frame", {}).get("value"), "neon")
        self.assertEqual(style.get("color", {}).get("value"), "#f5c451")


if __name__ == "__main__":
    unittest.main()
