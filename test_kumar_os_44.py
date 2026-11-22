import time
import unittest

from kumar_os_v4_state import (ensure_v4_fields, battery_level, charge_to_full, buy_second_battery,
                               battery_cap, check_daily_limit, consume_daily_limit, charge_battery)
from kumar_os_crypto import snapshot, buy, sell, price_at, COINS
from kumar_os_terminal import list_targets, execute
from kumar_os_modules_v4 import install, APP_CATALOG


class DummyBot:
    def __init__(self):
        self.economy = {}

    def get_global_data(self):
        return {"economy": self.economy}

    def get_user_economy(self, uid, *_):
        return self.economy.setdefault(str(uid), {"balance": 0, "os_plan": "free"})


NOW = 2_000_000_000


class KumarOS44Tests(unittest.TestCase):
    def fresh(self, plan="free", balance=200_000):
        econ = {"balance": balance, "os_plan": plan, "os_installed_apps": ["crypto_tracker", "exploit_lab"]}
        ensure_v4_fields(econ, now=NOW)
        econ["os_battery"]["level"] = 40.0
        econ["os_battery"]["updated_at"] = NOW
        return econ

    # battery
    def test_full_charge_costs_15000_and_fills_to_100(self):
        econ = self.fresh()
        charge_to_full(econ, NOW)
        self.assertEqual(econ["balance"], 185_000)
        self.assertAlmostEqual(battery_level(econ, NOW), 100.0, places=1)

    def test_full_charge_refused_when_already_full(self):
        econ = self.fresh()
        charge_to_full(econ, NOW)
        with self.assertRaises(ValueError):
            charge_to_full(econ, NOW)
        self.assertEqual(econ["balance"], 185_000)

    def test_second_battery_raises_cap_to_200(self):
        econ = self.fresh()
        self.assertEqual(battery_cap(econ), 100)
        buy_second_battery(econ, NOW)
        self.assertEqual(econ["balance"], 135_000)
        self.assertEqual(battery_cap(econ), 200)
        econ["os_battery"]["level"] = 150.0
        econ["os_battery"]["updated_at"] = NOW
        self.assertAlmostEqual(battery_level(econ, NOW), 150.0, places=1)
        charge_battery(econ, 500, NOW)
        self.assertEqual(battery_level(econ, NOW), 200.0)
        with self.assertRaises(ValueError):
            buy_second_battery(econ, NOW)
        self.assertEqual(econ["balance"], 135_000)

    def test_battery_purchases_need_money(self):
        econ = self.fresh(balance=1000)
        with self.assertRaises(ValueError):
            charge_to_full(econ, NOW)
        with self.assertRaises(ValueError):
            buy_second_battery(econ, NOW)
        self.assertEqual(econ["balance"], 1000)

    # daily limits for FREE
    def test_free_plan_has_two_uses_per_day(self):
        econ = self.fresh()
        for _ in range(2):
            check_daily_limit(econ, "exploit_lab", now=NOW)
            consume_daily_limit(econ, "exploit_lab", now=NOW)
        with self.assertRaises(ValueError):
            check_daily_limit(econ, "exploit_lab", now=NOW)
        check_daily_limit(econ, "ghost_tools", now=NOW)  # other feature has its own counter

    def test_limit_resets_next_day(self):
        econ = self.fresh()
        for _ in range(2):
            consume_daily_limit(econ, "exploit_lab", now=NOW)
        check_daily_limit(econ, "exploit_lab", now=NOW + 86400)

    def test_pro_is_unlimited(self):
        econ = self.fresh(plan="pro")
        for _ in range(10):
            check_daily_limit(econ, "exploit_lab", now=NOW)
            consume_daily_limit(econ, "exploit_lab", now=NOW)
        self.assertEqual(econ.get("os_daily_uses", {}), {})

    def test_free_inject_limit_applies_in_terminal(self):
        bot = DummyBot()
        bot.economy["42"] = {"balance": 0, "os_plan": "free", "os_installed_apps": ["exploit_lab"], "os_username": "me"}
        bot.economy["7"] = {"balance": 0, "os_plan": "free", "os_username": "victim", "nickname": "Жертва"}
        for kind in ("adware", "miner"):
            execute(bot, 42, f"inject @victim {kind}")
            bot.economy["42"]["os_terminal"]["cooldowns"]["inject"] = 0  # skip 2-minute cooldown in test
        with self.assertRaises(ValueError):
            execute(bot, 42, "inject @victim skimmer")

    # targets
    def test_targets_list_excludes_self_and_profiles_without_username(self):
        bot = DummyBot()
        bot.economy["1"] = {"nickname": "Я", "os_username": "me"}
        bot.economy["2"] = {"nickname": "Аня", "os_username": "anya", "os_plan": "pro"}
        bot.economy["3"] = {"nickname": "Без ника"}
        bot.economy["4"] = {"nickname": "Гость", "os_username": "guest1", "os_role": "guest"}
        rows = list_targets(bot, 1)
        self.assertEqual([r["username"] for r in rows], ["anya"])
        self.assertEqual(rows[0]["plan"], "PRO")

    # crypto
    def test_prices_are_deterministic_and_positive(self):
        for coin in COINS:
            self.assertEqual(price_at(coin, 500), price_at(coin, 500))
            for h in range(0, 500, 37):
                self.assertGreater(price_at(coin, h), 0)

    def test_snapshot_shape(self):
        econ = self.fresh(plan="pro")
        snap = snapshot(econ, NOW)
        self.assertEqual(len(snap["coins"]), 3)
        for c in snap["coins"]:
            self.assertEqual(len(c["history"]), 24)
            self.assertIn("change_pct", c)

    def test_buy_then_sell_takes_fee_and_keeps_books(self):
        econ = self.fresh(plan="pro", balance=10_000)
        buy(econ, "KUM", 1000, NOW)
        units = snapshot(econ, NOW)["holdings"]["KUM"]["units"]
        self.assertGreater(units, 0)
        self.assertEqual(econ["balance"], 9_000)
        sell(econ, "KUM", units, NOW)
        self.assertEqual(snapshot(econ, NOW)["holdings"]["KUM"]["units"], 0)
        self.assertLess(econ["balance"], 10_000)   # two 2% fees, so a loss
        self.assertGreater(econ["balance"], 9_000)

    def test_crypto_refused_on_free_and_when_not_installed(self):
        econ = self.fresh(plan="free", balance=5000)
        econ["os_installed_apps"].append("crypto_tracker")
        with self.assertRaises(PermissionError):
            buy(econ, "KUM", 100, NOW)
        econ2 = self.fresh(plan="pro", balance=5000)
        econ2["os_installed_apps"] = []
        with self.assertRaises(ValueError):
            buy(econ2, "KUM", 100, NOW)

    def test_sell_more_than_owned_is_refused(self):
        econ = self.fresh(plan="pro", balance=5000)
        buy(econ, "PNT", 500, NOW)
        with self.assertRaises(ValueError):
            sell(econ, "PNT", 10_000, NOW)

    def test_catalog_now_sells_exploit_and_ghost_to_free(self):
        self.assertEqual(APP_CATALOG["exploit_lab"]["required_plan"], "free")
        self.assertEqual(APP_CATALOG["ghost_tools"]["required_plan"], "free")
        self.assertFalse(APP_CATALOG["crypto_tracker"].get("soon"))


if __name__ == "__main__":
    unittest.main()
