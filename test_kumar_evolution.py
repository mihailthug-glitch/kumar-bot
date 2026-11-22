"""Kumar Evolution, этап 1: восстановление, инвестиции, уровни, покупка, начисления."""
import unittest

import kumar_evolution as E


class Wallet:
    """Заглушка кошелька: debit ведёт себя как kumar_tx.debit (нет денег — исключение)."""

    def __init__(self, balance):
        self.balance = balance
        self.calls = []

    def debit(self, amount):
        self.calls.append(amount)
        if amount > self.balance:
            raise ValueError("Не хватает напасов")
        self.balance -= amount
        return amount


class EvolutionTests(unittest.TestCase):
    def setUp(self):
        self.root = {}
        self.now = 1_000_000.0
        self.st = E.ensure_state(self.root, self.now)

    def restore_all_mandatory(self, level=1):
        for bid in E.MANDATORY:
            b = self.st["buildings"][bid]
            b["level"] = level
            b["last_tick_ts"] = self.now

    # ---- каталог и старт ----
    def test_catalog_has_24_buildings_and_city_starts_ruined(self):
        self.assertEqual(len(E.CATALOG), 24)
        self.assertEqual(len(self.st["buildings"]), 24)
        self.assertTrue(all(b["level"] == 0 for b in self.st["buildings"].values()))
        self.assertEqual(E.city_level(self.st), 0)

    def test_costs_are_tiered_not_uniform(self):
        self.assertLess(E.stage_cost("bakery", 0), E.stage_cost("mayor", 0))
        self.assertLess(E.stage_cost("mayor", 0), E.stage_cost("bridge", 0))

    # ---- восстановление и частичный остаток ----
    def test_only_needed_amount_is_debited(self):
        w = Wallet(10_000)
        cost = E.stage_cost("bakery", 0)                        # 2000
        E.invest(self.st, 1, "bakery", cost - 500, self.now, w.debit)
        r = E.invest(self.st, 2, "bakery", 1000, self.now, w.debit)
        self.assertEqual(r["accepted"], 500)                    # списалось не 1000, а 500
        self.assertEqual(r["returned"], 500)
        self.assertEqual(w.balance, 10_000 - (cost - 500) - 500)
        self.assertEqual(self.st["buildings"]["bakery"]["level"], 1)

    def test_insufficient_funds_leaves_state_untouched(self):
        w = Wallet(50)
        with self.assertRaises(ValueError):
            E.invest(self.st, 1, "mayor", 1000, self.now, w.debit)
        b = self.st["buildings"]["mayor"]
        self.assertEqual((b["progress"], b["investors"], b["level"]), (0, {}, 0))
        self.assertEqual(w.balance, 50)

    def test_invalid_amounts_rejected(self):
        w = Wallet(10**9)
        for bad in (0, -5, 5, "abc", E.MAX_OP + 1):
            with self.assertRaises(E.EvolutionError):
                E.invest(self.st, 1, "house", bad, self.now, w.debit)
        self.assertEqual(w.calls, [])                            # до списания дело не доходит

    def test_unknown_building_rejected(self):
        with self.assertRaises(E.EvolutionError):
            E.invest(self.st, 1, "nope", 100, self.now, Wallet(1000).debit)

    # ---- идемпотентность ----
    def test_same_request_id_is_applied_once(self):
        w = Wallet(10_000)
        E.invest(self.st, 1, "house", 200, self.now, w.debit, req_id="r-1")
        r = E.invest(self.st, 1, "house", 200, self.now, w.debit, req_id="r-1")
        self.assertTrue(r["duplicate"])
        self.assertEqual(w.balance, 9_800)
        self.assertEqual(self.st["buildings"]["house"]["progress"], 200)

    def test_failed_request_can_be_retried_with_same_id(self):
        poor = Wallet(10)
        with self.assertRaises(ValueError):
            E.invest(self.st, 1, "house", 200, self.now, poor.debit, req_id="r-9")
        rich = Wallet(10_000)
        r = E.invest(self.st, 1, "house", 200, self.now, rich.debit, req_id="r-9")
        self.assertFalse(r.get("duplicate", False))
        self.assertEqual(self.st["buildings"]["house"]["progress"], 200)

    # ---- уровни ----
    def test_upgrade_cost_grows_and_level_caps_at_10(self):
        self.assertGreater(E.stage_cost("house", 2), E.stage_cost("house", 1))
        self.st["buildings"]["house"]["level"] = E.MAX_LEVEL
        with self.assertRaises(E.EvolutionError):
            E.invest(self.st, 1, "house", 100, self.now, Wallet(10**6).debit)

    def test_city_level_only_rises_when_all_mandatory_reach_it(self):
        self.restore_all_mandatory(1)
        self.assertEqual(E.city_level(self.st), 1)
        self.st["buildings"]["mayor"]["level"] = 5          # одно здание не поднимает город
        self.assertEqual(E.city_level(self.st), 1)
        self.st["buildings"]["bank"]["level"] = 2
        self.assertEqual(E.city_level(self.st), 1)

    def test_city_reaches_level_10_when_all_mandatory_are_max(self):
        self.restore_all_mandatory(E.MAX_LEVEL)
        self.assertEqual(E.city_level(self.st), E.MAX_LEVEL)

    # ---- инвесторы ----
    def test_investor_shares_are_proportional_and_kept(self):
        w1, w2 = Wallet(10**6), Wallet(10**6)
        cost = E.stage_cost("bank", 0)
        E.invest(self.st, 1, "bank", 3 * cost // 4, self.now, w1.debit)
        E.invest(self.st, 2, "bank", cost // 4, self.now, w2.debit)
        v1 = E.building_view(self.st, "bank", 1)
        v2 = E.building_view(self.st, "bank", 2)
        self.assertAlmostEqual(v1["my_share"], 0.75, places=2)
        self.assertAlmostEqual(v2["my_share"], 0.25, places=2)

    def test_investment_stays_after_building_is_sold(self):
        self.restore_all_mandatory(1)
        b = self.st["buildings"]["post"]
        b["level"] = 1
        w = Wallet(10**6)
        E.invest(self.st, 7, "post", 100, self.now, w.debit)
        E.buy(self.st, 9, "post", self.now, Wallet(10**6).debit)
        self.assertEqual(self.st["buildings"]["post"]["investors"], {"7": 100})
        self.assertEqual(self.st["buildings"]["post"]["owner_id"], "9")

    # ---- покупка ----
    def test_buy_requires_restoration_and_single_owner(self):
        with self.assertRaises(E.EvolutionError):
            E.buy(self.st, 1, "hotel", self.now, Wallet(10**7).debit)
        self.st["buildings"]["hotel"]["level"] = 1
        E.buy(self.st, 1, "hotel", self.now, Wallet(10**7).debit)
        with self.assertRaises(E.EvolutionError):
            E.buy(self.st, 2, "hotel", self.now, Wallet(10**7).debit)
        self.assertEqual(self.st["buildings"]["hotel"]["owner_id"], "1")

    def test_buy_without_money_fails_and_changes_nothing(self):
        self.st["buildings"]["hotel"]["level"] = 1
        with self.assertRaises(ValueError):
            E.buy(self.st, 1, "hotel", self.now, Wallet(10).debit)
        self.assertIsNone(self.st["buildings"]["hotel"]["owner_id"])
        self.assertEqual(self.st["treasury"], 0)

    def test_purchase_money_goes_to_treasury(self):
        self.st["buildings"]["hotel"]["level"] = 1
        E.buy(self.st, 1, "hotel", self.now, Wallet(10**7).debit)
        self.assertEqual(self.st["treasury"], E.TIERS["large"][1])

    # ---- начисления ----
    def _paid_building(self):
        self.st["buildings"]["bakery"]["level"] = 1
        self.st["buildings"]["bakery"]["last_tick_ts"] = self.now
        E.buy(self.st, 5, "bakery", self.now, Wallet(10**7).debit)
        E.invest(self.st, 7, "bakery", 100, self.now, Wallet(10**6).debit)  # уже восстановлено — это улучшение

    def test_hourly_accrual_pays_owner_investors_and_treasury(self):
        self._paid_building()
        got = {}

        def credit(uid, napas, auth, reason):
            got[uid] = got.get(uid, 0) + napas
        r = E.accrue(self.st, self.now + 3600, credit)
        self.assertEqual(r["hours"], 1)
        budget = E.hourly_napas("bakery", 1)
        self.assertLessEqual(sum(got.values()), budget)           # выплаты не больше бюджета
        self.assertGreater(got[5], 0)                              # владелец
        self.assertGreater(got[7], 0)                              # инвестор
        self.assertEqual(self.st["buildings"]["bakery"]["last_tick_ts"], self.now + 3600)

    def test_repeated_accrual_does_not_double_pay(self):
        self._paid_building()
        credit = lambda *a: None
        E.accrue(self.st, self.now + 3600, credit)
        r = E.accrue(self.st, self.now + 3600, credit)
        self.assertEqual(r["hours"], 0)

    def test_offline_accrual_is_capped(self):
        self._paid_building()
        paid = []
        E.accrue(self.st, self.now + 3600 * 100, lambda uid, n, a, reason: paid.append(n))
        one_hour = E.hourly_napas("bakery", 1)
        self.assertLessEqual(sum(paid), one_hour * E.MAX_OFFLINE_HOURS)

    def test_building_without_owner_sends_owner_share_to_treasury(self):
        self.st["buildings"]["bakery"]["level"] = 1
        self.st["buildings"]["bakery"]["last_tick_ts"] = self.now
        dist = E.hourly_distribution(self.st, "bakery")
        self.assertEqual(dist["owner_napas"], 0)
        self.assertEqual(dist["owner_napas"] + sum(dist["investor_napas"].values()) + dist["treasury_napas"],
                         dist["napas"])

    def test_distribution_never_exceeds_budget(self):
        for bid in E.CATALOG:
            for lvl in range(1, E.MAX_LEVEL + 1):
                self.st["buildings"][bid]["level"] = lvl
                self.st["buildings"][bid]["investors"] = {"1": 30, "2": 70}
                self.st["buildings"][bid]["owner_id"] = "3"
                d = E.hourly_distribution(self.st, bid)
                paid = d["owner_napas"] + sum(d["investor_napas"].values()) + d["treasury_napas"]
                self.assertEqual(paid, d["napas"], (bid, lvl))

    # ---- сохранение ----
    def test_state_is_json_compatible(self):
        import json
        self._paid_building()
        json.dumps(self.root)     # не падает: только dict/list/str/int/float/None


class ConstructionTests(unittest.TestCase):
    def setUp(self):
        self.root = {}
        self.now = 500.0
        self.st = E.ensure_state(self.root, self.now)

    def test_next_city_plan_starts_with_all_mandatory(self):
        plan = E.next_city_plan(self.st)
        self.assertEqual(plan["target"], 1)
        self.assertEqual(len(plan["missing"]), len(E.MANDATORY))
        expected = sum(E.stage_cost(b, 0) for b in E.MANDATORY)
        self.assertEqual(plan["remaining"], expected)

    def test_progress_reduces_remaining_by_exact_amount(self):
        before = E.next_city_plan(self.st)["remaining"]
        E.invest(self.st, 1, "mayor", 300, self.now, Wallet(10**6).debit)
        self.assertEqual(E.next_city_plan(self.st)["remaining"], before - 300)

    def test_plan_lists_only_unfinished_buildings(self):
        for bid in E.MANDATORY:
            self.st["buildings"][bid]["level"] = 1
        plan = E.next_city_plan(self.st)
        self.assertEqual(plan["target"], 2)
        self.assertEqual(len(plan["missing"]), len(E.MANDATORY))
        self.st["buildings"]["bank"]["level"] = 2
        self.assertNotIn("bank", [m["id"] for m in E.next_city_plan(self.st)["missing"]])

    def test_plan_is_empty_at_max_city_level(self):
        for bid in E.MANDATORY:
            self.st["buildings"][bid]["level"] = E.MAX_LEVEL
        self.assertIsNone(E.next_city_plan(self.st)["target"])

    def test_building_levelup_creates_news(self):
        cost = E.stage_cost("bakery", 0)
        E.invest(self.st, 1, "bakery", cost, self.now, Wallet(10**6).debit)
        self.assertTrue(any("Пекарня" in n["text"] for n in self.st["news"]))

    def test_city_levelup_creates_news_only_when_it_actually_rises(self):
        for bid in E.MANDATORY[:-1]:
            self.st["buildings"][bid]["level"] = 1
        last = E.MANDATORY[-1]
        cost = E.stage_cost(last, 0)
        E.invest(self.st, 1, last, cost, self.now, Wallet(10**6).debit)
        self.assertTrue(any("Город поднялся до уровня 1" in n["text"] for n in self.st["news"]))

    def test_news_is_capped(self):
        for i in range(E.NEWS_MAX + 20):
            E._news(self.st, i, f"n{i}")
        self.assertEqual(len(self.st["news"]), E.NEWS_MAX)
        self.assertEqual(self.st["news"][-1]["text"], f"n{E.NEWS_MAX + 19}")

    def test_city_names_cover_levels_0_to_10(self):
        self.assertEqual(len(E.CITY_NAMES), E.MAX_LEVEL + 1)
        self.assertEqual(E.city_name(0), "Руины")
        self.assertEqual(E.city_name(10), "Легендарный город будущего")


class PortfolioTests(unittest.TestCase):
    def setUp(self):
        self.root = {}
        self.now = 2000.0
        self.st = E.ensure_state(self.root, self.now)
        self.st["buildings"]["bakery"]["level"] = 1
        self.st["buildings"]["bakery"]["last_tick_ts"] = self.now
        self.st["buildings"]["hotel"]["level"] = 1
        self.st["buildings"]["hotel"]["last_tick_ts"] = self.now

    def test_portfolio_lists_investments_and_hourly_income(self):
        E.invest(self.st, 7, "bakery", 500, self.now, Wallet(10**6).debit)
        pf = E.portfolio(self.st, 7)
        self.assertEqual(pf["total_invested"], 500)
        self.assertEqual(len(pf["items"]), 1)
        self.assertAlmostEqual(pf["items"][0]["share"], 1.0)
        self.assertGreater(pf["hour_napas"], 0)
        self.assertEqual(pf["day_napas"], pf["hour_napas"] * 24)

    def test_owner_sees_owner_income_and_empty_for_strangers(self):
        E.buy(self.st, 5, "hotel", self.now, Wallet(10**7).debit)
        pf = E.portfolio(self.st, 5)
        self.assertEqual(pf["owned"], 1)
        self.assertGreater(pf["hour_napas"], 0)
        self.assertEqual(E.portfolio(self.st, 99)["items"], [])

    def test_leaderboards_rank_by_amount_and_count(self):
        E.invest(self.st, 1, "bakery", 900, self.now, Wallet(10**6).debit)
        E.invest(self.st, 2, "bakery", 50, self.now, Wallet(10**6).debit)
        E.buy(self.st, 3, "hotel", self.now, Wallet(10**7).debit)
        lb = E.leaderboards(self.st)
        self.assertEqual(lb["investors"][0]["id"], "1")
        self.assertEqual(lb["owners"][0]["id"], "3")

    def test_listing_only_by_owner_and_unlist(self):
        E.buy(self.st, 5, "hotel", self.now, Wallet(10**7).debit)
        with self.assertRaises(E.EvolutionError):
            E.list_for_sale(self.st, 6, "hotel", 5000, self.now)
        E.list_for_sale(self.st, 5, "hotel", 5000, self.now)
        self.assertEqual(self.st["buildings"]["hotel"]["sale_price"], 5000)
        E.list_for_sale(self.st, 5, "hotel", None, self.now)
        self.assertIsNone(self.st["buildings"]["hotel"]["sale_price"])

    def test_sale_moves_money_and_ownership_keeps_investors(self):
        E.buy(self.st, 5, "hotel", self.now, Wallet(10**7).debit)
        E.invest(self.st, 7, "hotel", 1000, self.now, Wallet(10**6).debit)
        E.list_for_sale(self.st, 5, "hotel", 20000, self.now)
        treasury_before = self.st["treasury"]
        got = {}
        buyer_wallet = Wallet(50000)
        r = E.buy_from_owner(self.st, 8, "hotel", self.now, buyer_wallet.debit,
                             lambda uid, amt: got.__setitem__(uid, got.get(uid, 0) + amt))
        self.assertEqual(buyer_wallet.balance, 30000)
        self.assertEqual(got[5], 20000 - int(20000 * E.SALE_FEE))
        self.assertEqual(self.st["treasury"] - treasury_before, int(20000 * E.SALE_FEE))
        self.assertEqual(self.st["buildings"]["hotel"]["owner_id"], "8")
        self.assertEqual(self.st["buildings"]["hotel"]["investors"], {"7": 1000})
        self.assertIsNone(self.st["buildings"]["hotel"]["sale_price"])

    def test_cannot_buy_unlisted_own_or_twice(self):
        E.buy(self.st, 5, "hotel", self.now, Wallet(10**7).debit)
        cr = lambda u, a: None
        with self.assertRaises(E.EvolutionError):
            E.buy_from_owner(self.st, 8, "hotel", self.now, Wallet(10**6).debit, cr)   # не выставлено
        E.list_for_sale(self.st, 5, "hotel", 1000, self.now)
        with self.assertRaises(E.EvolutionError):
            E.buy_from_owner(self.st, 5, "hotel", self.now, Wallet(10**6).debit, cr)   # своё
        E.buy_from_owner(self.st, 8, "hotel", self.now, Wallet(10**6).debit, cr)
        with self.assertRaises(E.EvolutionError):
            E.buy_from_owner(self.st, 9, "hotel", self.now, Wallet(10**6).debit, cr)   # уже продано

    def test_failed_purchase_changes_nothing(self):
        E.buy(self.st, 5, "hotel", self.now, Wallet(10**7).debit)
        E.list_for_sale(self.st, 5, "hotel", 5000, self.now)
        with self.assertRaises(ValueError):
            E.buy_from_owner(self.st, 8, "hotel", self.now, Wallet(10).debit, lambda u, a: None)
        self.assertEqual(self.st["buildings"]["hotel"]["owner_id"], "5")
        self.assertEqual(self.st["buildings"]["hotel"]["sale_price"], 5000)

    def test_sale_is_idempotent_by_request_id(self):
        E.buy(self.st, 5, "hotel", self.now, Wallet(10**7).debit)
        E.list_for_sale(self.st, 5, "hotel", 5000, self.now)
        cr = lambda u, a: None
        E.buy_from_owner(self.st, 8, "hotel", self.now, Wallet(10**6).debit, cr, req_id="x1")
        r = E.buy_from_owner(self.st, 8, "hotel", self.now, Wallet(10**6).debit, cr, req_id="x1")
        self.assertTrue(r.get("duplicate"))


if __name__ == "__main__":
    unittest.main()
