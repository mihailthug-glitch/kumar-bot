import asyncio
import unittest

from kumar_os_v4_state import ensure_v4_fields, battery_level, spend_battery, charge_to_full, buy_second_battery, battery_cap
from kumar_os_crypto import buy, sell, snapshot, price_at, COINS
from kumar_os_personal import create_command, delete_command, toggle_command, status, MAX_COMMANDS
from kumar_os_modules_v4 import APP_CATALOG


class FakeMgr:
    def __init__(self):
        self.economy = {}
        self.clients = {}

    def _records(self):
        return self.economy.setdefault("account_ai_accounts", {})

    def _mask_phone(self, phone):
        return "+•••" + phone[-4:]

    def _open(self, value):
        return value


class FakeB:
    def __init__(self):
        self.ACCOUNT_AI = FakeMgr()
        self.saves = 0

    async def save_memory_to_storage(self, force=False, reason=None):
        self.saves += 1

    def kumar_os_module_enabled(self, uid, module_id):
        return True


NOW = 2_000_000_000


class KumarOS45Tests(unittest.TestCase):
    def econ(self, plan="pro", balance=50_000):
        e = {"balance": balance, "os_plan": plan, "os_installed_apps": ["crypto_tracker"]}
        ensure_v4_fields(e, now=NOW)
        return e

    # battery accounting regressions
    def test_battery_spend_is_exact_and_second_battery_full_charge_works(self):
        e = self.econ(balance=100_000)
        e["os_battery"]["level"] = 73.5
        e["os_battery"]["updated_at"] = NOW
        self.assertAlmostEqual(spend_battery(e, 8, NOW), 65.5)
        buy_second_battery(e, NOW)
        self.assertEqual(battery_cap(e), 200)
        e["os_battery"]["level"] = 61.25
        e["os_battery"]["updated_at"] = NOW
        charge_to_full(e, NOW)
        self.assertEqual(battery_level(e, NOW), 200)
        self.assertEqual(e["balance"], 20_000)

    def test_apps_with_action_level_battery_cost_are_not_double_charged_on_launch(self):
        from kumar_os_modules_v4 import APP_CATALOG
        self.assertEqual(APP_CATALOG["terminal"]["battery_cost"], 0)
        self.assertEqual(APP_CATALOG["defender"]["battery_cost"], 0)
        self.assertEqual(APP_CATALOG["exploit_lab"]["battery_cost"], 0)

    # crypto P&L
    def test_profit_and_loss_follow_the_price(self):
        e = self.econ()
        buy(e, "KUM", 10_000, NOW)
        snap = snapshot(e, NOW)
        pos = snap["holdings"]["KUM"]
        self.assertEqual(pos["cost"], 10_000)
        self.assertAlmostEqual(pos["value"], round(pos["units"] * price_at("KUM", NOW // 3600), 2), places=1)
        self.assertEqual(snap["balance"], 40_000)
        self.assertEqual(snap["total_cost"], 10_000)
        self.assertIsNotNone(pos["pnl_pct"])
        # later hour: the same units are worth a different amount
        later = snapshot(e, NOW + 3600 * 40)
        self.assertNotEqual(later["holdings"]["KUM"]["value"], pos["value"])

    def test_partial_sell_reduces_cost_basis_proportionally(self):
        e = self.econ()
        buy(e, "PNT", 8_000, NOW)
        units = snapshot(e, NOW)["holdings"]["PNT"]["units"]
        sell(e, "PNT", units / 2, NOW)
        pos = snapshot(e, NOW)["holdings"]["PNT"]
        self.assertAlmostEqual(pos["cost"], 4_000, delta=0.5)

    def test_full_sell_clears_position(self):
        e = self.econ()
        buy(e, "MRK", 1_000, NOW)
        units = snapshot(e, NOW)["holdings"]["MRK"]["units"]
        sell(e, "MRK", units, NOW)
        self.assertNotIn("MRK", snapshot(e, NOW)["holdings"])
        self.assertEqual(snapshot(e, NOW)["total_cost"], 0)

    def test_legacy_plain_units_still_load(self):
        e = self.econ()
        e["os_crypto"] = {"holdings": {"KUM": 2.5}}
        pos = snapshot(e, NOW)["holdings"]["KUM"]
        self.assertEqual(pos["units"], 2.5)
        self.assertIsNone(pos["pnl_pct"])

    # personal Kumar
    def test_custom_command_create_list_toggle_delete(self):
        B = FakeB()
        asyncio.run(create_command(B, 42, ".Погода", "Скажи прогноз на завтра"))
        st = status(B, 42)
        self.assertEqual(st["commands"][0]["name"], "погода")
        self.assertTrue(st["commands"][0]["enabled"])
        asyncio.run(toggle_command(B, 42, "погода", False))
        self.assertFalse(status(B, 42)["commands"][0]["enabled"])
        asyncio.run(delete_command(B, 42, "погода"))
        self.assertEqual(status(B, 42)["commands"], [])
        self.assertGreaterEqual(B.saves, 3)

    def test_command_name_rules(self):
        B = FakeB()
        for bad in ("a", "помощь", "статус", "with space", "x" * 25):
            with self.assertRaises(ValueError, msg=bad):
                asyncio.run(create_command(B, 42, bad, "инструкция"))
        with self.assertRaises(ValueError):
            asyncio.run(create_command(B, 42, "ok_name", "   "))

    def test_command_limit(self):
        B = FakeB()
        for i in range(MAX_COMMANDS):
            asyncio.run(create_command(B, 42, f"cmd{i:02d}", "текст"))
        with self.assertRaises(ValueError):
            asyncio.run(create_command(B, 42, "one_more", "текст"))

    def test_personal_app_is_a_system_app(self):
        self.assertTrue(APP_CATALOG["personal_kumar"]["system"])


if __name__ == "__main__":
    unittest.main()
