"""Kumar World: покупки за напасы, дома и казна. Чистая логика, без aiogram и сети."""
import unittest

import kumar_evolution as E
import kumar_world as KW
import kumar_world_economy as KWE

NOW = 1_000_000.0


def fresh():
    root = {}
    st = E.ensure_state(root, NOW)
    for bid in ("park", "bank", "school"):
        st["buildings"][bid]["level"] = 3
        st["buildings"][bid]["disabled"] = False
        st["buildings"][bid]["owner_id"] = None
    st["treasury"] = 0
    econ = {"balance": 1_000_000}
    return root, st, econ


class ItemPurchaseTests(unittest.TestCase):
    def test_purchase_charges_grants_and_fills_treasury(self):
        root, st, econ = fresh()
        price = KWE.ITEM_PRICES["kw_map"]
        r = KWE.buy_item(root, st, econ, 1, "kw_map", "tx-1", NOW)
        self.assertEqual(r["price"], price)
        self.assertEqual(econ["balance"], 1_000_000 - price)
        self.assertEqual(root["kumar_world"]["inventory"]["1"], {"kw_map": 1})
        self.assertEqual(st["treasury"], price)
        self.assertEqual(root["kumar_world"]["history"][-1]["kind"], "item_buy")

    def test_insufficient_balance_changes_nothing(self):
        root, st, econ = fresh()
        econ["balance"] = 10
        with self.assertRaisesRegex(KWE.WorldEconomyError, "Не хватает"):
            KWE.buy_item(root, st, econ, 1, "kw_bike", "tx-2", NOW)
        self.assertEqual(econ["balance"], 10)
        self.assertEqual(root["kumar_world"]["inventory"], {})
        self.assertEqual(st["treasury"], 0)
        self.assertEqual(root["kumar_world"]["txs"], [])

    def test_full_inventory_is_checked_before_charge(self):
        root, st, econ = fresh()
        bag = root.setdefault("kumar_world", {}).setdefault("inventory", {}).setdefault("1", {})
        for i in range(KW.MAX_SLOTS):
            bag[f"kw_other_{i}"] = 1
        with self.assertRaisesRegex(KWE.WorldEconomyError, "полон"):
            KWE.buy_item(root, st, econ, 1, "kw_map", "tx-3", NOW)
        self.assertEqual(econ["balance"], 1_000_000)
        self.assertEqual(st["treasury"], 0)

    def test_unknown_item_and_bad_tx_id_rejected(self):
        root, st, econ = fresh()
        with self.assertRaises(KWE.WorldEconomyError):
            KWE.buy_item(root, st, econ, 1, "kw_nuke", "tx-4", NOW)
        with self.assertRaises(KWE.WorldEconomyError):
            KWE.buy_item(root, st, econ, 1, "kw_map", "", NOW)
        with self.assertRaises(KWE.WorldEconomyError):
            KWE.buy_item(root, st, econ, 1, "kw_map", "x" * (KWE.MAX_TX_ID + 1), NOW)
        self.assertEqual(econ["balance"], 1_000_000)

    def test_repeated_transaction_is_not_charged_twice(self):
        root, st, econ = fresh()
        KWE.buy_item(root, st, econ, 1, "kw_key", "tx-dup", NOW)
        again = KWE.buy_item(root, st, econ, 1, "kw_key", "tx-dup", NOW + 1)
        self.assertEqual(again, {"duplicate": True})
        self.assertEqual(econ["balance"], 1_000_000 - KWE.ITEM_PRICES["kw_key"])
        self.assertEqual(root["kumar_world"]["inventory"]["1"], {"kw_key": 1})
        self.assertEqual(st["treasury"], KWE.ITEM_PRICES["kw_key"])

    def test_same_client_tx_id_is_scoped_per_user(self):
        root, st, econ1 = fresh()
        econ2 = {"balance": 1_000_000}
        KWE.buy_item(root, st, econ1, 1, "kw_key", "shared-id", NOW)
        result = KWE.buy_item(root, st, econ2, 2, "kw_key", "shared-id", NOW + 1)
        self.assertNotEqual(result, {"duplicate": True})
        self.assertEqual(econ1["balance"], 1_000_000 - KWE.ITEM_PRICES["kw_key"])
        self.assertEqual(econ2["balance"], 1_000_000 - KWE.ITEM_PRICES["kw_key"])

    def test_legacy_unscoped_tx_ids_remain_idempotent(self):
        root, st, econ = fresh()
        root.setdefault("kumar_world", {})["txs"] = ["legacy-id"]
        result = KWE.buy_item(root, st, econ, 1, "kw_key", "legacy-id", NOW)
        self.assertEqual(result, {"duplicate": True})
        self.assertEqual(econ["balance"], 1_000_000)


class HomePurchaseTests(unittest.TestCase):
    def test_buy_home_charges_and_credits_treasury(self):
        root, st, econ = fresh()
        price = KWE.home_price(st, "school")
        r = KWE.buy_home(root, st, econ, 1, "school", "h-1", NOW)
        self.assertEqual(r["price"], price)
        self.assertEqual(econ["balance"], 1_000_000 - price)
        self.assertEqual(st["treasury"], price)
        self.assertEqual(root["kumar_world"]["homes"], {"1": "school"})

    def test_second_home_for_same_player_rejected(self):
        root, st, econ = fresh()
        KWE.buy_home(root, st, econ, 1, "school", "h-2", NOW)
        with self.assertRaisesRegex(KWE.WorldEconomyError, "уже есть дом"):
            KWE.buy_home(root, st, econ, 1, "bank", "h-3", NOW)

    def test_occupied_building_rejected(self):
        root, st, econ = fresh()
        KWE.buy_home(root, st, econ, 1, "school", "h-4", NOW)
        with self.assertRaisesRegex(KWE.WorldEconomyError, "занято"):
            KWE.buy_home(root, st, econ, 2, "school", "h-5", NOW)
        self.assertEqual(econ["balance"], 1_000_000 - KWE.home_price(st, "school"))

    def test_closed_building_rejected(self):
        root, st, econ = fresh()
        st["buildings"]["school"]["level"] = 0
        with self.assertRaisesRegex(KWE.WorldEconomyError, "разрушено"):
            KWE.buy_home(root, st, econ, 1, "school", "h-6", NOW)
        st["buildings"]["school"]["level"] = 3
        st["buildings"]["bank"]["disabled"] = True
        with self.assertRaisesRegex(KWE.WorldEconomyError, "отключено"):
            KWE.buy_home(root, st, econ, 1, "bank", "h-7", NOW)

    def test_insufficient_balance_for_home(self):
        root, st, econ = fresh()
        econ["balance"] = 1
        with self.assertRaises(KWE.WorldEconomyError):
            KWE.buy_home(root, st, econ, 1, "school", "h-8", NOW)
        self.assertEqual(root["kumar_world"]["homes"], {})
        self.assertEqual(st["treasury"], 0)

    def test_home_survives_closure_and_reopening(self):
        root, st, econ = fresh()
        KWE.buy_home(root, st, econ, 1, "school", "h-9", NOW)
        st["buildings"]["school"]["level"] = 0
        self.assertEqual(root["kumar_world"]["homes"], {"1": "school"})  # не удалён
        self.assertIsNone(KW.view(root, {}, {}, 1, NOW, lambda u: "x")["home"])
        st["buildings"]["school"]["level"] = 2
        self.assertEqual(root["kumar_world"]["homes"]["1"], "school")

    def test_treasury_not_touched_by_rewards(self):
        root, st, econ = fresh()
        before = st["treasury"]
        KW.grant_item(root, 1, "kw_map", 3)
        KW.grant_home(root, 2, "bank", {"bank": {"level": 3}})
        self.assertEqual(st["treasury"], before)
        self.assertEqual(econ["balance"], 1_000_000)

    def test_history_keeps_all_purchase_kinds(self):
        root, st, econ = fresh()
        KWE.buy_item(root, st, econ, 1, "kw_map", "a", NOW)
        KWE.buy_home(root, st, econ, 1, "school", "b", NOW)
        kinds = [h["kind"] for h in root["kumar_world"]["history"]]
        self.assertEqual(kinds, ["item_buy", "home_buy"])


if __name__ == "__main__":
    unittest.main()
